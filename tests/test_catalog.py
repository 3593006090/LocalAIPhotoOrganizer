import test_v2
from organizer import schemes
from organizer.web import catalog, queries, review, board


class Catalog(test_v2.Prepared):
    def change(self,keys,restore=False):
        return catalog.update(self.db,dict(keys=keys,restore=restore,revision=catalog.choices(self.db)["revision"]))

    def test_reversible_and_preserves_review(self):
        self.save(self.entry(1))
        before=board.info(self.db,1)
        tags=review.catalog(self.db)
        keys=["scheme:2","tag:角色设定"]
        self.change(keys)
        listing=queries.library(self.db,dict(board=True))
        self.assertNotIn(2,listing["schemes"])
        self.assertNotIn("角色设定",listing["tags"].values())
        self.assertEqual(tags,review.catalog(self.db))
        self.assertEqual(before,board.info(self.db,1))
        self.assertEqual(listing["total"],self.count)
        self.change(keys,True)
        listing=queries.library(self.db,dict(board=True))
        self.assertEqual(listing["schemes"][2],"示例")
        self.assertIn("角色设定",listing["tags"].values())

    def test_save_does_not_register_new_categories(self):
        before=review.catalog(self.db)
        draft=schemes.change(self.db,dict(name="抽样推荐方案",model="siglip",
                                         labels=[dict(name="夜色合影"),dict(name="插画")]))
        self.assertEqual(review.catalog(self.db),before)
        self.assertNotIn("夜色合影",queries.library(self.db,dict(board=True))["tags"].values())
        with self.db:
            frozen=schemes.freeze(self.db,draft["id"])
        self.assertEqual(review.catalog(self.db)[frozen["labels"][0]["id"]],"夜色合影")

    def test_deleted_scheme_still_has_history(self):
        schemes.change(self.db,dict(self.plan,delete=True))
        past=next(p for p in catalog.choices(self.db)["schemes"] if p["key"]=="scheme:2")
        self.assertFalse(past["saved"])
        self.change(["scheme:2"])
        self.assertFalse(queries.library(self.db,dict(board=True))["schemes"])
        self.assertEqual(self.scalar("SELECT count(*) FROM ai_runs"),1)

    def test_invalid_and_stale(self):
        rev=catalog.choices(self.db)["revision"]
        for keys in ([],["scheme:2","scheme:2"],["unknown","scheme:2"],[None]):
            with self.assertRaises(ValueError):
                self.change(keys)
        self.assertFalse(catalog.hidden(self.db))
        self.change(["scheme:2"])
        with self.assertRaises(ValueError):
            catalog.update(self.db,dict(keys=["tag:角色设定"],restore=False,revision=rev))
        self.assertEqual(catalog.hidden(self.db),{"scheme:2"})
