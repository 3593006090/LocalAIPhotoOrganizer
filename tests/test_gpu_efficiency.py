import ctypes
from contextlib import nullcontext
import unittest
from unittest.mock import Mock,patch

from organizer.ai import engine,models,tagging
from organizer.web import power


class EfficientReview(unittest.TestCase):
    def test_bad_reply_isolated_and_empty_selection_valid(self):
        names=("山","海")
        replies=models.parse_batch(["[1]","broken","[]","[2]"],
                                   lambda text:tagging.parse_selection(text,names,True))
        self.assertEqual(replies,[{"山"},None,set(),{"海"}])
        model=models.Models.__new__(models.Models)
        model.predict=Mock(return_value=replies)
        self.assertEqual(model.predict_tag_batch([[1],[2],[3],[4]],names),replies)

    def test_only_invalid_and_animated_images_run_singly(self):
        model=Mock(group_disabled=False)
        model.predict_tag_batch.return_value=[set(),None,{"海"}]
        model.predict_tags.return_value={"山"}
        model.predict_group.return_value=[["01","Y"],["01","N"]]
        batch=[(dict(version=i),images,dict(needsTags=True,reasons=["check"] if i in (0,3) else []),False)
               for i,images in enumerate([[1],[2,3],[4],[5]])]
        selection=Mock()
        selection.names=["山","海"]
        with patch.object(engine.frames,"check"),patch.object(engine.repo,"save"):
            mode,reasons=engine.review_batch(nullcontext(),1,model,batch,selection,engine.ReviewWindow(4))
        model.predict_tag_batch.assert_called_once_with([[1],[4],[5]],selection.names)
        model.predict_group.assert_called_once_with([([1],False),([5],False)])
        self.assertEqual([c.args[0] for c in model.predict_tags.call_args_list],[[2,3],[4]])
        self.assertEqual([c.args[1] for c in selection.refine.call_args_list],[set(),{"山"},{"山"},{"海"}])
        self.assertEqual(mode,"3 张并行")
        self.assertIn("动图独立处理",reasons)
        self.assertIn("仅重试格式异常项",reasons)

    def test_pressure_recovers_without_duplicate_work(self):
        window=engine.ReviewWindow(4)
        widths=[]
        def limited(part):
            widths.append(len(part))
            if len(part)>2:
                raise models.BatchMemoryError()
            return part
        results=window.collect([1,2,3,4],limited,set())
        self.assertEqual(results,{1:1,2:2,3:3,4:4})
        self.assertEqual(widths,[4,2,2])
        self.assertEqual(window.peak,2)
        model=Mock(group_disabled=True)
        for _ in range(8):
            window.advance(model)
        self.assertEqual(window.limit,3)
        self.assertFalse(model.group_disabled)
        for _ in range(8):
            window.advance(model)
        self.assertEqual(window.limit,4)
        window.collect([1,2],Mock(side_effect=models.BatchMemoryError()),set())
        self.assertEqual(window.limit,1)
        for _ in range(8):
            window.advance(model)
        self.assertEqual(window.limit,2)


class Power(unittest.TestCase):
    def setUp(self):
        self.driver=power.Driver.__new__(power.Driver)
        self.driver.session=ctypes.c_void_p(1)
        self.driver.call=Mock()
        self.exe="python.exe"
        self.app=power.App()
        self.app.name=self.exe
        self.app.friendly="LPO"
        self.profile=power.Profile()
        self.profile.name=power.profile_name(self.exe)
        self.profile.apps=1
        self.setting=power.Setting()
        self.setting.value[0]=1
        self.handle=ctypes.c_void_p(2)
        self.driver.find=Mock(return_value=(self.handle,self.app,self.profile,self.setting))

    def test_restore_only_owned_override(self):
        self.driver.set_mode(self.exe,"default")
        self.driver.call.assert_called_once_with(0xe4a26362,self.driver.session,self.handle,power.PSTATE)
        self.driver.call.reset_mock()
        self.setting.location=1
        self.driver.set_mode(self.exe,"default")
        self.driver.call.assert_not_called()

    def test_no_external_profile_write(self):
        for obj,key,bad in [(self.profile,"name","Other"),(self.profile,"apps",2),
                            (self.profile,"predefined",1),(self.app,"friendly","Other")]:
            with self.subTest(key=key):
                value=getattr(obj,key)
                setattr(obj,key,bad)
                with self.assertRaises(ValueError):
                    self.driver.set_mode(self.exe,"default")
                setattr(obj,key,value)
        self.driver.call.assert_not_called()

    def test_requires_explicit_confirmation_and_readback(self):
        with patch.object(power,"executable",return_value=self.exe), \
             patch.object(power,"session",side_effect=lambda:nullcontext(self.driver)) as session, \
             patch.object(power,"telemetry",return_value=[]):
            for invalid in [{},{"mode":"high"},{"mode":"high","confirm":1},{"mode":"global","confirm":True}]:
                with self.assertRaises(ValueError):
                    power.control(invalid)
            session.assert_not_called()
            with self.assertRaisesRegex(ValueError,"回读"):
                power.control({"mode":"default","confirm":True})
