"""Opt-in, process-only face index. Never store biometric data in the catalog."""
from uuid import uuid4
import hashlib
import numpy as np
from ..ai import frames
from ..ai.models import ROOT
from ..search.vectors import unit
from .subjects import source,typed_ids
from .queries import library

FILES = {
    'face_detection_yunet_2023mar.onnx':'8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4',
    'face_recognition_sface_2021dec.onnx':'0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'
}


class Faces:
    def __init__(self):
        import cv2
        paths = []
        for file,digest in FILES.items():
            path = ROOT/'faces'/file
            with path.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest() != digest:
                    raise ValueError('模型校验失败')
            paths.append(str(path))
        self.detector = cv2.FaceDetectorYN.create(paths[0],'',(320,320),.9)
        self.encoder = cv2.FaceRecognizerSF.create(paths[1],'')

    def detect(self,image):
        import cv2
        pixels = cv2.cvtColor(np.asarray(image.convert('RGB')),cv2.COLOR_RGB2BGR)
        w,h = image.size
        self.detector.setInputSize((w,h))
        _,faces = self.detector.detect(pixels)
        result = []
        if faces is not None:
            for face in faces:
                x,y,a,b = map(float,face[:4])
                if min(a,b)<40 or x<0 or y<0 or x+a>w or y+b>h:
                    continue
                aligned = self.encoder.alignCrop(pixels,face)
                if cv2.Laplacian(aligned,cv2.CV_64F).var()<25:
                    continue
                # Fuse mirror views only after alignment, never mix two faces in a group shot.
                original = unit(self.encoder.feature(aligned).flatten())
                flipped = unit(self.encoder.feature(cv2.flip(aligned,1)).flatten())
                result.append(([x/w,y/h,a/w,b/h],unit(original+flipped)))
        return result


def extract(db,model,v):
    row = source(db,v)
    image = frames.decode(row,frames.snapshot(row),first_only=True,edge=1280)[0]
    return model.detect(image)


def handle(db,state,data):
    action = data['action']
    if action == 'enable':
        state.people = None
        v = int(data['version'])
        scope = data['filter']
        if scope.get('semantic') or scope.get('similar'):
            raise ValueError('请先退出语义或相似搜索')
        ids = library(db,dict(scope,reviewQueue=True,formatCounts=False))['ids']
        ids = typed_ids(db,ids,data,"photo")
        if v not in ids:
            raise ValueError('请选择范围内一张照片')
        try:
            model = Faces()
            refs = extract(db,model,v)
        except Exception:
            raise ValueError('请检查照片及本地 OpenCV、YuNet、SFace 安装') from None
        if not refs:
            raise ValueError('无可用人脸，请换一张清晰正面照片')
        token = uuid4().hex
        revision = db.execute("SELECT revision FROM review_settings").fetchone()[0]
        state.people = dict(token=token,refs=refs,ids=[i for i in ids if i!=v],
                            model=model,version=v,revision=revision)
        return dict(token=token,boxes=[box for box,_ in refs],total=len(ids)-1)
    q = getattr(state,'people',None)
    if not q or q['token']!=data.get('token'):
        raise ValueError('人物检索已关闭')
    if action=='clear':
        state.people = None
        return {}
    if action!='match' or type(data.get('face'))!=int or not 0<=data['face']<len(q['refs']):
        raise ValueError('请点选一张脸')
    if q['revision']!=db.execute("SELECT revision FROM review_settings").fetchone()[0]:
        raise ValueError('范围已变化，请重新启用')
    frames.verify(source(db,q['version']))
    vector = q['refs'][data['face']][1]
    start = int(data['offset'])
    hits = []
    errors = 0
    for v in q['ids'][start:start+12]:
        try:
            faces = extract(db,q['model'],v)
        except Exception:
            errors += 1
            continue
        if faces:
            score,box = max((float(vector@z),box) for box,z in faces)
            if score >= .45:
                hits.append((v,box,score))
    return dict(hits=hits,errors=errors)
