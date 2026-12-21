"""Password policy for FleetDesk accounts."""

MIN_PASSWORD_LENGTH = 12


def validate_password(candidate: str) -> list[str]:
    problems = []
    if len(candidate) < MIN_PASSWORD_LENGTH:
        problems.append(f"password must have at least {MIN_PASSWORD_LENGTH} characters")
    if candidate.lower() == candidate:
        problems.append("password needs an uppercase letter")
    return problems
