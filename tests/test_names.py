from dirlume.names import (
    dedupe,
    find_date,
    is_generic,
    propose_rule_name,
    safe_relative,
    slugify,
    standardize_folder,
    standardize_name,
)


def test_standard_example():
    assert standardize_name("Lease Renewal 2026.pdf", "pdf", "x") == "lease-renewal-2026.pdf"  # 1.3: date only as a suffix


def test_date_moves_to_the_end_and_is_not_duplicated():
    assert standardize_name("home_2025-02-21.xlsx", "xlsx", "x") == "home-2025-02-21.xlsx"
    assert standardize_name("20250221_scan.pdf", "pdf", "x") == "scan-2025-02-21.pdf"


def test_rejects_paths_and_empty():
    assert "/" not in standardize_name("../../etc/passwd", "", "fallback")
    assert standardize_name("", "txt", "orig.txt") == "orig.txt"


def test_unicode_and_odd_names():
    assert standardize_name("résumé – Ünïcödé.txt", "txt", "x") == "resume-unicode.txt"
    assert standardize_name("日本語のメモ.txt", "txt", "x") == "日本語のメモ.txt"
    assert standardize_name("emoji 🎉 party.md", "md", "x") == "emoji-party.md"
    assert standardize_name("UPPER CASE NOTES.TXT", "txt", "x") == "upper-case-notes.txt"
    assert standardize_name("multi.dots.in.name.tar.gz", "gz", "x") == "multi-dots-in-name.tar.gz"
    assert standardize_name("no_extension", "", "x") == "no-extension"


def test_generic_names_rebuilt_from_content():
    assert is_generic("Scan 12") and is_generic("IMG_0042") and is_generic("untitled 3")
    out = propose_rule_name("Document (3).pdf", "pdf", "Taxes", "2024-04-01", "Filed federal tax return")
    assert out == "filed-federal-tax-return-2024-04-01.pdf"


def test_camera_names_keep_counter():
    assert propose_rule_name("IMG_1294.jpg", "jpg", "Iceland 2024", "2024-09-01") == "iceland-1294-2024-09-01.jpg"


def test_find_date():
    assert find_date("x 2026-03-04 y") == "2026-03-04"
    assert find_date("report_2025_07") == "2025-07"
    assert find_date("plan 2026") == "2026"
    assert find_date("nothing") is None


def test_folder_and_slug():
    assert standardize_folder("10-19 Work") == "10-19-work"
    assert standardize_folder("Ünïcödé Folder") == "unicode-folder"
    assert slugify("Hello_World.v2") == "hello-world-v2"


def test_dedupe_case_insensitive():
    assert dedupe("a.txt", {"a.txt"}) == "a-2.txt"
    assert dedupe("A.txt", {"a.txt", "a-2.txt"}) == "A-3.txt"


def test_safe_relative():
    assert safe_relative("../x") is None
    assert safe_relative("/etc") is None
    assert safe_relative("a/./b") == "a/b"


def test_non_latin_marks_preserved():
    # regression: NFKD folding turned ダ into タ
    assert standardize_folder("子フォルダ") == "子フォルダ"
    assert standardize_name("ガイド.txt", "txt", "x") == "ガイド.txt"
