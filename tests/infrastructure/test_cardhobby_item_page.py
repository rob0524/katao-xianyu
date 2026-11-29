from katao_xianyu.infrastructure.cardhobby_item_page import _JQIMG_RE


def test_jqimg_regex_extracts_main_image():
    html = '''
    <span class="jqzoom">
      <img jqimg="https://images.cardhobby.com/abc.jpg?imageView2/2/w/600"
           src="https://images.cardhobby.com/abc.jpg?imageView2/2/w/350" />
    </span>
    '''
    match = _JQIMG_RE.search(html)
    assert match is not None
    assert match.group(1).startswith("https://images.cardhobby.com/abc.jpg")
