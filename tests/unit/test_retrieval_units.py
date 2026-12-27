"""Parsing, chunking, redaction, embeddings and fusion units."""

from __future__ import annotations

import io

import numpy as np
import pytest

from airag.core.redaction import REDACTED, contains_secret, is_secret_path, redact
from airag.retrieval.chunking import chunk_code, chunk_document, chunk_markdown, estimate_tokens
from airag.retrieval.embeddings import HashEmbedder, from_blob, hash_embed, to_blob
from airag.retrieval.search import Hit, fts_query, rrf_fuse


def test_markdown_chunks_follow_headings() -> None:
    text = "# Title\n\nintro\n\n## Install\n\nrun it\n\n## Usage\n\nuse it\n"
    chunks = chunk_markdown(text, max_chars=40, overlap=0)
    assert len(chunks) >= 2
    assert all(c.start_line <= c.end_line for c in chunks)
    assert any("Install" in c.text for c in chunks)


def test_python_chunks_have_symbols_and_lines() -> None:
    src = "import os\n\n\ndef alpha():\n    return 1\n\n\nclass Beta:\n    def gamma(self):\n        return 2\n"
    chunks = chunk_code(src, "python", max_chars=60, overlap=0)
    symbols = {c.symbol for c in chunks}
    assert "alpha" in symbols
    assert any(s and "Beta" in s for s in symbols)
    alpha = next(c for c in chunks if c.symbol == "alpha")
    assert alpha.start_line == 4


def test_chunk_document_handles_empty_and_huge_lines() -> None:
    assert chunk_document("", "text", max_chars=100, overlap=10) == []
    chunks = chunk_document("x" * 5000, "text", max_chars=1000, overlap=100)
    assert len(chunks) >= 5
    assert all(len(c.text) <= 1100 for c in chunks)


def test_estimate_tokens_is_positive() -> None:
    assert estimate_tokens("") <= 1
    assert estimate_tokens("abcd" * 10) == 10


def test_redaction_removes_common_secret_shapes() -> None:
    # All values below are synthetic and invalid.
    aws_id = "AKIA" + "ABCDEFGHIJKLMNOP"
    text = (
        f"aws {aws_id}\n"
        "ghp_" + "a" * 36 + "\n"
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc\n-----END OPENSSH " + "PRIVATE KEY-----\n"
        "password = 'hunter2hunter2'\n"
    )
    out, n = redact(text)
    assert n >= 3
    assert aws_id not in out
    assert "ghp_" + "a" * 36 not in out
    assert "PRIVATE KEY-----\nabc" not in out
    assert REDACTED in out
    assert contains_secret(text)
    assert not contains_secret("ordinary prose about keys and passwords")


@pytest.mark.parametrize("kind", ["str", "str | None", "Optional[str]", "Annotated[str, Field(repr=False)]", "typing.Final"])
def test_a_secret_with_a_type_in_front_of_it_is_hidden(kind: str) -> None:
    for quote in "'\"":
        out, n = redact(f"class A:\n    db_password: {kind} = {quote}hunter2hunter2{quote}\n    port: int = 5432\n")
        assert n and "hunter2" not in out and out.startswith("class A:\n    db_password: ") and out.endswith("\n    port: int = 5432\n"), out
    assert redact("api_key: str = 'example-key-1234'\npassword: str\nname: str = 'some-long-name'\n")[1] == 0
    assert redact("if token_secret: assert x == 'some-long-value'")[1] == 0, "a comparison is no assignment"


def test_secret_paths() -> None:
    for p in [".env", "config/.env.production", "id_rsa", "deploy/key.pem", "kaggle.json", ".ssh/id_ed25519"]:
        assert is_secret_path(p), p
    for p in ["README.md", "src/env.py", ".env.example"]:
        assert not is_secret_path(p), p


def test_hash_embeddings_deterministic_and_normalised() -> None:
    a = hash_embed("the quick brown fox", 256)
    b = hash_embed("the quick brown fox", 256)
    assert np.array_equal(np.asarray(a), np.asarray(b))
    assert abs(float(np.linalg.norm(np.array(a))) - 1.0) < 1e-5
    assert HashEmbedder().semantic is False
    assert np.allclose(np.asarray(from_blob(to_blob(a))), np.asarray(a, dtype=np.float32))


def test_fts_query_neutralises_operators() -> None:
    q = fts_query('foo" OR bar NEAR(x) *')
    assert '"' in q  # tokens are quoted
    assert "NEAR(" not in q.replace('"NEAR"', "")
    assert fts_query("   ") == ""


def test_rrf_fuse_rewards_agreement() -> None:
    def h(cid: int) -> Hit:
        return Hit(chunk_id=cid, document_id="d", project_id="p", path=f"{cid}.md", text="", start_line=1,
                   end_line=1, symbol="", kind="text", classification="public", score=0.0)

    fused = rrf_fuse([[h(1), h(2)], [h(2), h(3)]], k=60, limit=3)
    assert fused[0].chunk_id == 2


def test_pdf_parser_rejects_garbage() -> None:
    import pytest

    from airag.retrieval.parsers import ParseError, ParseSkip, parse_bytes

    with pytest.raises((ParseError, ParseSkip)):
        parse_bytes("bad.pdf", b"%PDF-1.4 this is not really a pdf", max_bytes=1 << 20)


def test_binary_and_oversize_are_skipped() -> None:
    import pytest

    from airag.retrieval.parsers import ParseSkip, parse_bytes

    with pytest.raises(ParseSkip):
        parse_bytes("blob.bin", bytes(range(256)) * 10, max_bytes=1 << 20)
    with pytest.raises(ParseSkip):
        parse_bytes("big.txt", b"a" * 2000, max_bytes=1000)


def test_docx_zip_bomb_guard() -> None:
    import zipfile

    import pytest

    from airag.retrieval.parsers import ParseError, ParseSkip, parse_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "<w:document>" + "A" * 30_000_000 + "</w:document>")
    with pytest.raises((ParseError, ParseSkip)):
        parse_bytes("bomb.docx", buf.getvalue(), max_bytes=50 << 20)


def test_words_are_searched_in_all_their_forms_but_not_by_short_beginnings() -> None:
    assert {'"close"', '"closes"', '"closed"', '"closing"'} <= set(fts_query("closing").split(" OR "))
    assert '"policy"' in fts_query("policies").split(" OR ") or '"policy"*' in fts_query("policies")
    assert '"stop"' in fts_query("stopped").split(" OR ")
    assert '"segment"*' in fts_query("segments")                    # also finds segment_max_bytes
    assert "*" not in fts_query("car claim class")                  # not carrier, claimed_amount, classic
    assert fts_query("hl4092") == '"hl4092"' and fts_query("größe") == '"größe"'


def test_lexical_vectors_only_fill_up_keyword_results(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from airag.retrieval.service import LEXICAL_FILL

    def hit(i: int) -> Hit:
        return Hit(i, "d", "p", f"{i}.md", "t", 1, 1, "", "text", "private", 1.0, {"k": 1.0})

    keyword, vector = [hit(i) for i in range(5)], [hit(i) for i in (9, 4, 8)]
    order = [h.chunk_id for h in rrf_fuse([keyword, vector], limit=10, weights=[1.0, LEXICAL_FILL])]
    assert order[:5] == [0, 1, 2, 3, 4] and set(order[5:]) == {8, 9}
