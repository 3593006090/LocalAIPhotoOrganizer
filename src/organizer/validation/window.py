"""Blind review of isolated copies. Never write to the library."""
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

from PIL import ImageTk

from .. import scan,storage
from ..ai import engine,frames,models
from ..organize.winfiles import safe
from ..web import review
from . import labels
from .sampling import sample,copy_samples,QUOTA,SEED


class BlindReview:
    def __init__(self,root,db,answers,items):
        self.root,self.db,self.answers,self.items=root,db,answers,items
        self.votes=labels.records(answers)
        self.keys=list(items)
        self.pos=next((i for i,k in enumerate(self.keys) if k not in self.votes),0)
        root.title("LPO · 本机盲评")
        self.title=ttk.Label(root,font=("Microsoft YaHei",14))
        self.title.pack(pady=8)
        self.picture=ttk.Label(root)
        self.picture.pack()
        self.variables=[]
        options={"Y":"是","N":"否","U":"不确定"}
        for name,choices in zip(labels.FIELDS,[{**review.CATEGORIES,"U":"不确定"},options,options]):
            row=ttk.Frame(root)
            row.pack(anchor="w",padx=18,pady=5)
            ttk.Label(row,text=name,width=10).pack(side="left")
            var=tk.StringVar(root)
            self.variables.append(var)
            for value,title in choices.items():
                ttk.Radiobutton(row,text=title,variable=var,value=value).pack(side="left",padx=5)
        ttk.Label(root,text="普通动物、只长兽耳或尾巴的人选“否”。看不清时选“不确定”。").pack(pady=4)
        bar=ttk.Frame(root)
        bar.pack(pady=10)
        for name,command in [("上一张",lambda:self.show(self.pos-1)),("跳过",lambda:self.show(self.pos+1)),
                             ("保存并继续",self.save),("查看统计",self.stats),("退出",root.destroy)]:
            ttk.Button(bar,text=name,command=command).pack(side="left",padx=4)
        self.show(self.pos)

    def show(self,index):
        self.pos=index%len(self.keys)
        key=self.keys[self.pos]
        version=self.items[key][0]
        images=frames.read(review.item(self.db,version))
        image=images[len(images)//2]
        image.thumbnail((600,max(150,min(420,self.root.winfo_screenheight()-370))))
        self.photo=ImageTk.PhotoImage(image,master=self.root)
        self.picture.configure(image=self.photo)
        for var,value in zip(self.variables,self.votes.get(key,("","",""))):
            var.set(value)
        done=len(self.votes.keys() & self.items.keys())
        self.title.configure(text=f"第 {self.pos+1} / {len(self.keys)} 张　已保存 {done} 张　"
                             +("动画中间帧" if len(images)>1 else ""))

    def save(self):
        key=self.keys[self.pos]
        values=tuple(v.get() for v in self.variables)
        try:
            labels.save(self.answers,key,values)
        except ValueError as error:
            messagebox.showwarning("尚未保存",str(error),parent=self.root)
            return
        self.votes[key]=values
        for step in range(1,len(self.keys)+1):
            pos=(self.pos+step)%len(self.keys)
            if self.keys[pos] not in self.votes:
                self.show(pos)
                return
        self.show(self.pos)
        self.stats()

    def stats(self):
        messagebox.showinfo("本批次建议与人工答案对照",labels.summary(self.items,self.votes),parent=self.root)


def run(home):
    with_window=tk.Tk()
    with_window.withdraw()
    try:
        selected=filedialog.askdirectory(title="选取盲评样本目录",parent=with_window,mustexist=True)
        if not selected:
            return
        root=safe(Path(selected))
        folder=safe(home/".stage8")
        if root.is_relative_to(home) or home.is_relative_to(root):
            raise ValueError("请选与程序目录分开的图片文件夹")
        if not messagebox.askyesno("确认本机盲评",
                f"从 {root} 及子目录分格式随机抽取最多 300 个文件。\n"
                "在项目临时目录分析副本，正常退出后清理。不会整理原图。\n"
                f"每次点保存只将文件摘要和人工答案记在 {folder}，不影响正式图库。\n"
                "处理过程请看黑色窗口，是否开始？",parent=with_window):
            return
        print("正在抽样，随后会打开盲评窗口。请保留本窗口。",flush=True)
        chosen=sample(root,SEED,QUOTA)
        if not chosen:
            print("没有支持的样本")
            return
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            base=Path(tmp)
            src=base/"test"
            copy_samples(root,chosen,src)
            with storage.database(base/"db") as db:
                review.upgrade(db,base/"db")
                review.views(db)
                result=scan.run(db,scan.plan([src],[],base/"target",base/"db"))
                if result["errors"]:
                    print("扫描异常",len(result["errors"]))
                engine.execute(db,result["task"],models.Models(5300))
                items=labels.predictions(db)
                if not items:
                    print("无可评估结果，请查看扫描或模型异常。")
                    return
                print(f"抽取 {len(chosen)} 个文件，按内容去重后有 {len(items)} 份可评估。")
                with labels.database(folder) as answers:
                    BlindReview(with_window,db,answers,items)
                    with_window.deiconify()
                    with_window.mainloop()
    finally:
        try:
            with_window.destroy()
        except tk.TclError:
            pass

