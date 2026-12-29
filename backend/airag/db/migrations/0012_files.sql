-- Tables and Office files are read with their structure now. Only documents that this concerns are read again at the next run of the
-- index: DOCX and notebooks (headings, tables, cells), long CSV files (every passage begins with the names of the columns), and
-- spreadsheets and presentations, which were skipped until now.
UPDATE documents SET chunk_format = '' WHERE status = 'indexed'
    AND (language = 'docx' OR (language = 'csv' AND chunk_count > 1) OR lower(path) LIKE '%.ipynb');
UPDATE documents SET sha256 = '', mtime = 0 WHERE status IN ('skipped', 'error')
    AND (lower(path) LIKE '%.xlsx' OR lower(path) LIKE '%.xlsm' OR lower(path) LIKE '%.pptx' OR lower(path) LIKE '%.docx');
