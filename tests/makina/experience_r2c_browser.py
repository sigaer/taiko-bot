"""Exercise the exported file in an offline Chromium context. Requires Playwright, outside the bot environment."""
import argparse
from pathlib import Path
import shutil

from playwright.sync_api import sync_playwright


# The test invokes the rendered controls, not an alternate implementation of the navigation.
WALK = r"""
async id => {
    const $ = selector => document.querySelector(selector);
    const scenes = new Map(JSON.parse($('#data').textContent).map(scene => [scene.id, scene]));
    const scene = scenes.get(id);
    let replies = 0, clicks = 0, images = 0, online = 0;
    function require(value, message) {
        if (!value) throw new Error(document.body.dataset.page + ': ' + message);
    }
    async function move(key, node) {
        const target = id + '/' + key;
        if (document.body.dataset.page === target && !node) return;
        await new Promise((resolve, reject) => {
            const timeout = setTimeout(() => reject(new Error('Navigation stalled: ' + target)), 3500);
            window.addEventListener('hashchange', () => {
                clearTimeout(timeout);
                resolve();
            }, {once:true});
            if (node) node.click();
            else location.hash = '#' + target;
        });
        require(document.body.dataset.page === target, 'Unexpected destination ' + target);
    }
    for (const [key, data] of Object.entries(scene.pages)) {
        await move(key);
        replies++;
        require($('#command').textContent === (data.pressed || data.command), 'Mismatched command');
        require(document.querySelectorAll('#wire p').length === data.keyboard.length, 'Missing QQ commands');
        require($('#transcript').textContent === data.text, 'Mismatched fallback');
        require($('#caption').textContent === (data.caption || ''), 'Mismatched caption');
        if (data.command === 'makina 帮助') {
            const commands = document.querySelectorAll('#transcript span');
            require(commands.length > 0, 'Missing inline commands');
            for (const command of commands) {
                if (command.textContent.length <= 16)
                    require(command.offsetHeight <= parseFloat(getComputedStyle(command).lineHeight) + 1,
                            'Short inline command wrapped');
            }
        }
        if (data.image) {
            await $('#image').decode();
            require($('#image').naturalWidth === data.width && $('#image').naturalHeight === data.height, 'Image size');
            images++;
        } else require(!$('#transcript').hidden, 'Text reply hidden');
        require(document.documentElement.scrollWidth <= innerWidth, 'Horizontal overflow');
        if (innerWidth <= 390) {
            require($('#next span').offsetHeight <= 21, 'Wrapped mobile navigation');
        }
        require(!document.querySelector('a[disabled], button[disabled], #external a, #external button'), 'Dead control');
        for (const link of document.querySelectorAll('a[href]')) {
            const [other, step] = link.hash.slice(1).split('/');
            require(link.hash && link.hash !== '#' + id + '/' + key, 'No destination');
            require(scenes.has(other) && Object.hasOwn(scenes.get(other).pages, step), 'Broken link');
        }
        require(document.querySelectorAll('#buttons a').length === data.buttons.length, 'Missing action');
        online += data.external.length;
        for (const [i, button] of data.buttons.entries()) {
            const link = document.querySelectorAll('#buttons a')[i];
            require(link.textContent === (button.shown || button.label) &&
                    link.title === [...(button.via || []), button.wire || button.command].join(" → "), 'Action label');
            require(link.getBoundingClientRect().height >= 40, 'Action too small');
            await move(button.to, link);
            require($('#command').textContent === (button.wire || button.command) && scene.pages[button.to].command === button.command, 'Command was not executed');
            clicks++;
            await move(key);
        }
    }
    return {replies, clicks, images, online};
}
"""


def _weekly_choices(page, width):
    """Real pointer hit tests from the first letter, including the actions missing in the previous export."""
    url = page.url.split('#')[0] + '#mixed/1'
    for label, expected in (('加入第 1 首', 'makina 加入清单 目标 '), ('加入第 2 首', 'makina 加入清单 自主 '),
                            ('上一封', 'makina 回信 '), ('分享这一周', 'makina 分享 回信 ')):
        page.goto(url)
        page.wait_for_function("document.body.dataset.page === 'mixed/1'")
        button = page.locator('#buttons').get_by_role('link', name=label)
        wire = button.get_attribute('title')
        original = page.evaluate('''name => JSON.parse(document.querySelector('#data').textContent)
            .find(s => s.id === 'mixed').pages['1'].buttons.find(b => b.label === name).command''', label)
        phrase = {'加入第 1 首': '加入第1首', '加入第 2 首': '加入第2首',
                  '上一封': '上一封', '分享这一周': '预览回信分享'}[label]
        assert original.startswith(expected) and wire == 'makina ' + phrase
        if width <= 690:
            button.tap()
        else:
            button.click()
        page.wait_for_function("document.body.dataset.page !== 'mixed/1'")
        assert page.locator('#command').text_content() == wire
        if label == '分享这一周':
            for choice in ('确认分享', '取消分享'):
                assert page.locator('#buttons').get_by_role('link', name=choice).is_visible()


def _gestures(page, actors, width):
    first, last = actors[0], actors[-1]
    page.goto(page.url.split('#')[0] + '#' + first + '/1')
    page.wait_for_function('id => document.body.dataset.page === id', arg=first + '/1')
    page.locator('#text').click()
    assert page.locator('#transcript').is_visible()
    page.locator('#text').click()
    assert page.locator('#image').is_visible()
    page.locator('#zoom-in').click()
    assert page.locator('#viewer').is_visible()
    if page.locator('#native-size').is_visible():
        page.locator('#native-size').click()
        assert page.locator('#full').evaluate("image => image.clientWidth === image.naturalWidth")
    page.keyboard.press('Escape')
    # Inject a corrupt local picture only in this tab. The unmodified export is checked in separate tabs.
    original = page.locator('#transcript').text_content()
    page.locator('#image').evaluate("img => img.src = 'data:image/webp;base64,AA=='")
    page.locator('#transcript').wait_for(state='visible')
    assert page.locator('#transcript').text_content() == original
    assert not page.locator('#switcher').is_visible()
    assert '文字版' in page.locator('#caption').text_content()
    page.locator('#next').click()
    page.wait_for_function('id => document.body.dataset.page === id', arg=first + '/2')
    page.locator('#previous').click()
    page.wait_for_function('id => document.body.dataset.page === id', arg=first + '/1')
    assert page.locator('#image').is_visible()
    page.locator('#image').evaluate('img => img.decode()')
    page.locator('#choose-step').click()
    page.locator('#steps a').first.click()
    page.wait_for_function('id => document.body.dataset.page === id', arg=first + '/2')
    if width <= 900:
        if len(actors) > 1:
            page.locator('#mobile-actors').select_option(last)
    else:
        page.locator(f'#actors a[href="#{last}/1"]').click()
    if len(actors) > 1:
        page.wait_for_function('id => document.body.dataset.page === id', arg=last + '/1')
    if 'mixed' in actors:
        _weekly_choices(page, width)


def check(browser, url, width, height):
    failures = []

    def open_page():
        page = browser.new_page(offline=True, viewport=dict(width=width, height=height),
                                reduced_motion='reduce', has_touch=width <= 690)
        page.set_default_timeout(8000)
        page.on('pageerror', lambda error: failures.append(str(error)))
        page.on('request', lambda req: failures.append(req.url[:60]) if not req.url.startswith(('file:', 'data:')) else None)
        page.goto(url)
        return page

    page = open_page()
    actors = page.evaluate("JSON.parse(document.getElementById('data').textContent).map(s => s.id)")
    _gestures(page, actors, width)
    page.close()
    totals = dict(replies=0, clicks=0, images=0, online=0)
    for actor in actors:
        page = open_page()  # bound decoded image and navigation history to one scenario at a time
        result = page.evaluate(WALK, actor)
        page.close()
        for key, count in result.items():
            totals[key] += count
    if failures:
        raise AssertionError(failures)
    print(f'{width}×{height}', totals, 'browser errors and external requests: 0', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('index', type=Path)
    parser.add_argument('--width', type=int, choices=(320, 330, 375, 390, 1280), help='only this viewport')
    args = parser.parse_args()
    url = args.index.resolve(strict=True).as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=shutil.which('chromium'),
                                    args=['--disable-background-networking'])
        try:
            print('Chromium', browser.version, flush=True)
            for width, height in ((1280, 900), (390, 844), (375, 812), (330, 715), (320, 640)):
                if not args.width or args.width == width:
                    check(browser, url, width, height)
        finally:
            browser.close()


if __name__ == '__main__':
    main()
