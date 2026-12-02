import pytest

from packages.domain.uploads import UploadRejection, check_content, media_type

R = UploadRejection


@pytest.mark.parametrize(
    ("declared", "data", "expected"),
    [
        ("text/plain", b"analyst note", None),
        ("text/plain", b"\xef\xbb\xbfwith bom\r\n", None),
        ("text/csv", b"host,port\n192.0.2.1,443\n", None),
        ("application/xml", b'<?xml version="1.0"?><nmaprun/>', None),
        ("text/xml", b"  \n<nmaprun><!DOCTYPE nmaprun></nmaprun>", None),
        ("application/json", b'{"hosts": []}', None),
        ("image/png", b"\x89PNG\r\n\x1a\n rest", None),
        ("image/jpeg", b"\xff\xd8\xff\xe0 rest", None),
        ("application/octet-stream", b"x", R.UNSUPPORTED_TYPE),
        ("application/x-msdownload", b"MZ", R.UNSUPPORTED_TYPE),
        ("text/html", b"<html>", R.UNSUPPORTED_TYPE),
        ("image/svg+xml", b"<svg/>", R.UNSUPPORTED_TYPE),
        ("application/x-tar", b"ustar", R.UNSUPPORTED_TYPE),
        ("text/plain", b"", R.EMPTY),
        ("image/png", b"GIF89a", R.TYPE_MISMATCH),
        ("image/jpeg", b"\x89PNG\r\n\x1a\n", R.TYPE_MISMATCH),
        ("application/xml", b"not xml", R.TYPE_MISMATCH),
        ("text/plain", b"\xff\xfe\x00bad", R.INVALID_TEXT),
        ("text/plain", b"MZ\x90\x00\x03", R.INVALID_TEXT),
        (
            "application/xml",
            b'<!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><x>&xxe;</x>',
            R.XML_ENTITY,
        ),
        ("application/xml", b"<!DOCTYPE x [<!eNtItY a 'b'>]><x/>", R.XML_ENTITY),
        ("application/json", b"{not json", R.INVALID_JSON),
        ("application/json", b"[" * 100000, R.INVALID_JSON),
    ],
)
def test_content_checks(declared, data, expected):
    assert check_content(declared, data) is expected


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Application/XML; charset=utf-8", "application/xml"),
        ("text/plain", "text/plain"),
        ("", None),
        (None, None),
        ("; charset=utf-8", None),
    ],
)
def test_media_type_header(header, expected):
    assert media_type(header) == expected


def test_zip_uploads_need_a_local_file_header():
    from packages.domain.uploads import UploadRejection, check_content

    assert check_content("application/zip", b"PK\x03\x04rest") is None
    assert (
        check_content("application/zip", b"PK\x05\x06" + b"\x00" * 18)
        is UploadRejection.TYPE_MISMATCH
    )
    assert (
        check_content("application/zip", b"<nmaprun/>") is UploadRejection.TYPE_MISMATCH
    )
