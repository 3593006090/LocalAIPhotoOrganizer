BEGIN IMMEDIATE;
CREATE TABLE review_settings(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL,config TEXT);
INSERT INTO review_settings VALUES(1,0,NULL);
CREATE TABLE review_state(version INTEGER PRIMARY KEY REFERENCES versions,category TEXT REFERENCES categories,
 confirmed INTEGER NOT NULL DEFAULT 0,ignored_task INTEGER REFERENCES tasks);
CREATE TABLE excluded_images(image INTEGER PRIMARY KEY REFERENCES images,key TEXT NOT NULL UNIQUE);
CREATE TABLE tag_names(tag INTEGER PRIMARY KEY REFERENCES tags,name TEXT NOT NULL COLLATE NOCASE UNIQUE);
CREATE TABLE tag_routes(source INTEGER PRIMARY KEY REFERENCES tags,target INTEGER REFERENCES tags);
CREATE INDEX tag_destination ON tag_routes(target);
CREATE TABLE manual_tags(version INTEGER REFERENCES versions,tag INTEGER REFERENCES tags,
 present INTEGER NOT NULL,PRIMARY KEY(version,tag));
CREATE TABLE reviews(id INTEGER PRIMARY KEY,version INTEGER REFERENCES versions,batch TEXT,action TEXT,
 before_json TEXT,after_json TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX review_history ON reviews(version,id);
PRAGMA user_version=3;
COMMIT;
