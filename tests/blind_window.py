"""Exercise local Tk controls on synthetic copies without revealing any real image."""
from pathlib import Path
import tempfile
import tkinter as tk
from unittest.mock import patch

from organizer import storage
from organizer.web import review
from organizer.validation import labels,window
from test_oc import seed,ROOT


def check():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        base=Path(tmp)
        folder=seed(base)
        root=tk.Tk()
        root.withdraw()
        try:
            with storage.database(folder) as db,labels.database(base/"votes") as answers:
                review.views(db)
                items={"a":(1,["03","Y","U"]),"b":(2,["02","N","N"])}
                ui=window.BlindReview(root,db,answers,items)
                for var,value in zip(ui.variables,("03","Y","U")):
                    var.set(value)
                ui.save()
                assert ui.pos==1 and all(not var.get() for var in ui.variables)
                assert labels.records(answers)=={"a":("03","Y","U")}
                with patch.object(window.messagebox,"showinfo") as info:
                    ui.stats()
                    assert "100.0%" in info.call_args.args[1]
                ui.show(0)
                assert ui.variables[0].get()=="03"
                print("Blind review OK")
        finally:
            root.destroy()


if __name__=="__main__":
    check()

