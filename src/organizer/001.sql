BEGIN IMMEDIATE;
CREATE TABLE tasks(id INTEGER PRIMARY KEY, plan TEXT NOT NULL, state TEXT NOT NULL,
 started TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE roots(task INTEGER REFERENCES tasks, path TEXT, identity TEXT, PRIMARY KEY(task,path));
CREATE TABLE exclusions(task INTEGER REFERENCES tasks, path TEXT, kind TEXT, PRIMARY KEY(task,path,kind));
CREATE TABLE work_items(task INTEGER REFERENCES tasks, key TEXT, path TEXT, state TEXT DEFAULT 'pending', PRIMARY KEY(task,key));
CREATE INDEX queue ON work_items(task,state);
CREATE TABLE errors(task INTEGER REFERENCES tasks,path TEXT,stage TEXT,kind TEXT,reason TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX err_task ON errors(task);
CREATE TABLE images(id INTEGER PRIMARY KEY, original_path TEXT, original_name TEXT, original_hash TEXT);
CREATE TABLE versions(id INTEGER PRIMARY KEY,image INTEGER REFERENCES images, task INTEGER REFERENCES tasks,
 sha256 TEXT, format TEXT,width INTEGER,height INTEGER,frames TEXT,preview TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE exif(version INTEGER PRIMARY KEY REFERENCES versions,make TEXT,model TEXT,lens TEXT,
 orientation INTEGER,capture_time TEXT,offset TEXT,status TEXT);
CREATE TABLE files(image INTEGER PRIMARY KEY REFERENCES images,version INTEGER REFERENCES versions,
 key TEXT NOT NULL,path TEXT,name TEXT,identity TEXT,size INTEGER,mtime_ns INTEGER,ctime_ns INTEGER,
 sha256 TEXT,state TEXT,last_task INTEGER REFERENCES tasks);
CREATE UNIQUE INDEX active_path ON files(key) WHERE state!='missing';
CREATE INDEX by_identity ON files(identity,sha256);
CREATE INDEX by_hash ON files(sha256);
CREATE TABLE path_history(image INTEGER REFERENCES images,task INTEGER REFERENCES tasks,path TEXT,event TEXT);
PRAGMA application_id=1280331599;
PRAGMA user_version=1;
COMMIT;
