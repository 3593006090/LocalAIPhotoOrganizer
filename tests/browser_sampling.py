"""Exercise preview, recommendation and draft creation in a synthetic gallery."""
from unittest.mock import patch
from playwright.sync_api import expect

from browser_single import check
from organizer import storage
from organizer.web import sampling


class Demo:
    def __init__(self,*a,**kw):
        pass

    def predict(self,images):
        for i in range(len(images)):
            scores=[-20]*len(self.extra_prompts)
            scores[i%min(2,len(scores))]=-4
            yield [0]*len(sampling.rules.PROMPTS)+scores,None

    def enable_large(self):
        pass

    def predict_tags(self,images,names):
        return {names[0]}

    def release(self):
        pass


def run(page,server,folder,src,target):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(server.origin+"/#"+server.token)
    page.click("#plans")
    page.click(".sample-panel summary")
    page.select_option("#sampleScope","1")
    page.fill("#sampleCount","5001")
    page.click("#sampleDraw")
    expect(page.locator(".sample-panel")).to_contain_text("1 至 5000")
    page.fill("#sampleCount","5000")
    page.click("#sampleDraw")
    expect(page.locator(".sample-panel")).to_contain_text("抽取 24 张")
    page.fill("#sampleCount","13")
    page.click("#sampleDraw")
    expect(page.locator(".sample-grid img")).to_have_count(12)
    thumb=page.locator(".sample-grid img[src]").first
    expect(thumb).to_be_visible()
    assert thumb.evaluate("async img=>{await img.decode();return img.naturalWidth>0}")
    page.get_by_text("下一组",exact=True).click()
    expect(page.locator(".sample-grid img")).to_have_count(1)
    page.set_viewport_size(dict(width=360,height=760))
    assert page.locator(".sample-panel").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    page.set_viewport_size(dict(width=1280,height=800))
    page.click("#sampleAnalyze")
    expect(page.locator(".sample-types label")).to_have_count(2)
    expect(page.locator(".sample-types label").first).to_contain_text("7 张")
    page.locator(".sample-types input").last.uncheck()
    page.fill("#hint0","保留原有说明")
    page.click("#sampleAppend")
    expect(page.locator(".candidate")).to_have_count(6)
    expect(page.locator("#hint0")).to_have_value("保留原有说明")
    page.click(".sample-panel summary")
    page.click("#sampleAppend")
    expect(page.locator(".candidate")).to_have_count(6)
    expect(page.locator(".sample-panel")).to_contain_text("已在当前方案")
    page.fill("#schemeName","保留草稿")
    page.once("dialog",lambda d:d.dismiss())
    page.click("#sampleUse")
    expect(page.locator("#schemeName")).to_have_value("保留草稿")
    page.once("dialog",lambda d:d.accept())
    page.click("#sampleUse")
    expect(page.locator("#schemeName")).to_have_value("抽样推荐方案")
    expect(page.locator(".candidate")).to_have_count(1)
    expect(page.locator("#hint0")).to_have_value("多人合照或集体照")
    with storage.reader(folder) as db:
        assert db.execute("SELECT count(*) FROM schemes").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM ai_runs").fetchone()[0]==1
        assert not db.execute("SELECT count(*) FROM decisions WHERE state='confirmed'").fetchone()[0]
    page.get_by_text("保存方案",exact=True).click()
    expect(page.locator("#schemePick")).to_have_value("2")
    with storage.reader(folder) as db:
        assert db.execute("SELECT count(*) FROM schemes").fetchone()[0]==2
    page.click(".sample-panel summary")
    page.click("#sampleDraw")
    page.select_option("#sampleModel","qwen")
    page.check("#sampleOnlyCurrent")
    with page.expect_request("**/sample/analyze") as request:
        page.click("#sampleAnalyze")
    assert request.value.post_data_json["names"]==["人物合影"]
    assert request.value.post_data_json["onlyCurrent"]
    assert request.value.post_data_json["model"]=="qwen"
    expect(page.locator(".sample-actions")).to_contain_text("Qwen3-VL 2B ·")
    page.select_option("#sampleModel","qwen4")
    page.click("#sampleAnalyze")
    expect(page.locator(".sample-actions")).to_contain_text("Qwen3-VL 4B ·")
    expect(page.locator(".sample-types label")).to_have_count(1)
    expect(page.locator('#vocabulary option[value="人物合影"]')).to_have_count(0)
    expect(page.locator("#filter option",has_text="人物合影")).to_have_count(0)
    page.click("#close")
    # Give this sampled scheme a task snapshot, as in the archive filter.
    with storage.database(folder) as db:
        from organizer import schemes
        with db:
            from organizer.web import review
            review.views(db)
            edited=schemes.load(db,2)
            edited["labels"].append(dict(name="截图"))
            schemes.change(db,edited)
            scheme=schemes.freeze(db,2)
            db.execute("INSERT INTO ai_runs(task,config,state) VALUES(1,?,'done')",
                       (schemes.dump(dict(scheme=scheme)),))
    page.reload()
    def action(name):
        return page.get_by_role("button",name=name,exact=True)
    page.select_option("#filterScheme","2")
    page.select_option("#filter",label="人物合影")
    page.click("#cleanCatalog")
    plan=page.locator('input[value="scheme:2"]')
    label=page.locator('input[value="tag:人物合影"]')
    plan.check()
    action("勾选方案独有标签").click()
    expect(label).to_be_checked()
    expect(page.locator('input[value="tag:截图"]')).not_to_be_checked()
    page.once("dialog",lambda d:d.dismiss())
    action("清理所选").click()
    expect(label).to_be_checked()
    page.once("dialog",lambda d:d.accept())
    action("清理所选").click()
    expect(page.locator("#body")).to_contain_text("已清理 2 项")
    expect(page.locator("#filterScheme")).to_have_value("")
    expect(page.locator("#filter")).to_have_value("")
    expect(page.locator("#filterScheme option",has_text="抽样推荐方案")).to_have_count(0)
    expect(page.locator("#filter option",has_text="人物合影")).to_have_count(0)
    page.click("#close")
    page.click("#plans")
    expect(page.locator("#schemePick option",has_text="抽样推荐方案")).to_have_count(0)
    expect(page.locator('#vocabulary option[value="人物合影"]')).to_have_count(0)
    page.click(".sample-panel summary")
    page.click("#sampleDraw")
    page.click("#sampleAnalyze")
    page.click("#sampleUse")
    expect(page.locator("#schemeName")).to_have_value("抽样推荐方案 2")
    page.once("dialog",lambda d:d.accept())
    page.locator("#body").get_by_text("清理方案与标签",exact=True).click()
    action("已清理 · 恢复").click()
    page.set_viewport_size(dict(width=360,height=760))
    assert page.locator("#body").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    plan.check()
    label.check()
    page.once("dialog",lambda d:d.accept())
    action("恢复所选").click()
    expect(page.locator("#filterScheme option",has_text="抽样推荐方案")).to_have_count(1)
    expect(page.locator("#filter option",has_text="人物合影")).to_have_count(1)
    assert not errors,errors
    print("Edge sampling OK")


if __name__=="__main__":
    with patch.object(sampling.models,"Models",Demo):
        check(run)
