import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from organizer.web.server import Server
from test_oc import ROOT, seed
from PIL import Image, ImageDraw


def portrait(i):
    """Synthetic animal badges, independent of user images."""
    paper = ['#ffe1c7','#dfebff','#cdeee7','#ffe9bc','#ffdedd','#dde3ff'][i]
    ink = ['#263753','#2d405c','#354169','#b95735','#94583c','#263753'][i]
    im = Image.new('RGB',(400,400),paper)
    d = ImageDraw.Draw(im)
    cream = '#fffbf2'
    d.ellipse((50,45,350,345),fill=cream)
    d.ellipse((83,296,317,540),fill=ink)
    for x,s in [(105,1),(295,-1)]:
        if i==4:
            d.ellipse((x-66,62,x+66,190),fill=ink)
        else:
            d.polygon([(x-55*s,184),(x-42*s,35+i*4),(x+77*s,127)],fill=ink)
            d.polygon([(x-34*s,140),(x-28*s,77+i*4),(x+29*s,122)],fill='#ffaf9e')
    d.ellipse((57,99,343,328),fill=ink)
    d.polygon([(181,100),(219,100),(212,155),(250,255),(150,255),(190,155)],fill=cream)
    for x in (133,267):
        d.ellipse((x-23,166,x+23,212),fill='#101b32')
        d.ellipse((x-11,170,x+1,182),fill='white')
        d.ellipse((x-30,220,x+30,235),fill='#ee9388')
    d.ellipse((102,225,298,329),fill=cream)
    d.rounded_rectangle((169,228,231,263),16,fill='#152036')
    d.arc((158,247,200,288),0,175,fill=ink,width=5)
    d.arc((200,247,242,288),5,180,fill=ink,width=5)
    d.rounded_rectangle((90,322,310,365),18,fill=['#e06a62','#23968d','#ef8057','#407eca','#ed9572','#407eca'][i])
    d.ellipse((179,342,221,384),fill='#ffcf56')
    if i==3:
        pair=Image.new("RGB",(800,400))
        pair.paste(portrait(0))
        pair.paste(portrait(1),(400,0))
        return pair
    return im


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=ROOT) as d, Server(seed(Path(d), portrait)) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        browser = pw.chromium.launch(channel="msedge",headless=True)
        page = browser.new_page()
        page.goto(server.origin+"/#"+server.token)
        page.locator('.card input[type=checkbox]').first.check()
        def click(label):
            page.get_by_role('button',name=label,exact=True).first.click()
        click('OC 角色分组')
        click('找同一角色')
        stage = page.locator('.subject-stage').first
        expect(stage.locator('img')).to_have_attribute("alt","图片预览")
        box = stage.bounding_box()
        page.mouse.move(box["x"]+5,box["y"]+5)
        page.mouse.down()
        page.mouse.move(box["x"]+box["width"]-5,box["y"]+box["height"]-5)
        page.mouse.up()
        assert float(page.get_by_label('右',exact=True).first.input_value())<100
        page.get_by_label('左',exact=True).first.fill("10")
        click("标记当前框为特征")
        expect(page.get_by_text("编辑特征 1",exact=True)).to_be_visible()
        page.get_by_text("高级设置",exact=True).last.click()
        page.get_by_label("探索跨画风",exact=False).check()
        click("预览当前筛选 · 所有页")
        click("指定为插画并查找")
        panel = page.locator('.subject-search')
        expect(panel).to_contain_text('待核对 5',timeout=90000)
        panel.get_by_text("排除此框",exact=True).first.click()
        expect(panel).to_contain_text('待核对 5')
        panel.get_by_text("撤销",exact=True).click()
        click("是")
        expect(panel).to_contain_text('已确认 1')
        panel.get_by_text("撤销",exact=True).click()
        expect(panel).to_contain_text('已确认 0')
        for width in [390,900,1366,1920]:
            page.set_viewport_size(dict(width=width,height=860))
            assert page.locator(".oc-switch").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            if width==1366:
                page.mouse.move(0,0)
                expect(panel.locator('.oc-match img[alt="图片预览"]')).to_have_count(5)
                page.screenshot(path=str(ROOT/'subject-demo.png'))
        panel.get_by_placeholder('相册名称').fill('演示')
        click('保存参考及确认结果')
        expect(panel).to_contain_text('已保存')
        click('查看相册')
        expect(page.locator('.card')).to_have_count(1)
        click('OC 角色分组')
        click('找同一角色')
        expect(page.locator('.subject-search')).to_contain_text('演示')
        page.locator('.subject-search').get_by_text('继续查找',exact=True).click()
        expect(page.locator('.subject-stage')).to_have_count(1)
        click('清除相册筛选')
        expect(page.locator('.card')).to_have_count(6)
        page.locator('.card input[type=checkbox]').nth(1).check()
        click('OC 角色分组')
        click('找同一角色')
        page.get_by_label('右',exact=True).first.fill('60')
        click("预览当前筛选 · 所有页")
        click("指定为插画并查找")
        panel.get_by_placeholder('相册名称').fill('乙',timeout=90000)
        click('保存参考及确认结果')
        expect(panel).to_contain_text('已保存')
        page.keyboard.press('Escape')
        click('OC 角色分组')
        click('找同一角色')
        for name in ('演示','乙'):
            page.get_by_label('一起查找 '+name).check()
        click('指定为插画并预览所选相册（实验）')
        click('分析所选相册')
        expect(panel).to_contain_text('决定 0',timeout=90000)
        expect(panel.locator('.batch-card').first.locator('section')).to_have_count(2)
        for width in [390,900,1366,1920]:
            page.set_viewport_size(dict(width=width,height=900))
            assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            if width in (390,1366):
                page.screenshot(path=str(ROOT/f'batch-{width}.png'))
        click('查看大图')
        click('关闭预览')
        click('排除此框')
        expect(panel).to_contain_text('决定 1')
        page.once('dialog',lambda dlg:dlg.dismiss())
        click('找同一人物')
        expect(panel).to_contain_text('决定 1')
        click('撤销决定')
        expect(panel).to_contain_text('决定 0')
        card=panel.locator('.batch-card').filter(has=page.locator('img')).first
        for candidate in panel.locator('.batch-card').all():
            if candidate.locator('img').evaluate('img=>img.naturalWidth>img.naturalHeight'):
                card=candidate
                break
        assert card.locator('img').evaluate('img=>img.naturalWidth>img.naturalHeight')
        expect(card.locator('section')).to_have_count(2)
        card.scroll_into_view_if_needed()
        card.locator('input').first.fill('0')
        card.locator('input').nth(2).fill('50')
        card.locator('input').nth(4).fill('50')
        card.locator('input').nth(6).fill('100')
        card.locator('input').nth(6).press('Tab')
        page.screenshot(path=str(ROOT/'batch-pair.png'))
        card.get_by_text('是',exact=True).first.click()
        expect(panel).to_contain_text('决定 1')
        card=panel.locator('.batch-card').filter(has_text='已确认').first
        card.locator('input').first.fill('50')
        card.locator('input').nth(2).fill('100')
        card.get_by_text('是',exact=True).first.click()
        expect(panel).to_contain_text('决定 2')
        click('保存整批')
        click('返回相册')
        expect(panel.locator('.oc-actions>p').filter(has_text='2 张')).to_have_count(2)
        page.once('dialog',lambda dlg:dlg.accept())
        click('撤销上次追加')
        expect(panel.locator('.oc-actions>p').filter(has_text='1 张')).to_have_count(2)
        click('找同一人物')
        expect(page.locator('.subject-search')).to_contain_text('人脸特征仅用于本次本地检索')
        page.keyboard.press('Escape')
        browser.close()
        server.shutdown()
