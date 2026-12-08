from email_layout import quote, render


def test_render_escapes_and_adapts_to_phones():
    page = render(
        title="Salut <b>",
        preview="aperçu",
        content_html=quote("<script>x</script>"),
        button=("Ouvrir", 'https://portal.videolog.app/?a=1&b="2"'),
    )
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "Salut &lt;b&gt;" in page
    assert 'href="https://portal.videolog.app/?a=1&amp;b=&quot;2&quot;"' in page
    assert "max-width: 600px" in page and "width=device-width" in page
    assert page.count('href="https://portal.videolog.app/"') == 3  # logo et deux mentions du pied
