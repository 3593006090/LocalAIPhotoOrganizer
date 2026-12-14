BEGIN IMMEDIATE;
CREATE TABLE ai_runs(id INTEGER PRIMARY KEY, task INTEGER REFERENCES tasks, config TEXT NOT NULL,
 state TEXT NOT NULL, started TEXT DEFAULT CURRENT_TIMESTAMP, finished TEXT);
CREATE TABLE ai_items(run INTEGER REFERENCES ai_runs,version INTEGER REFERENCES versions,
 state TEXT NOT NULL, reason TEXT, PRIMARY KEY(run,version));
CREATE TABLE categories(code TEXT PRIMARY KEY,label TEXT UNIQUE);
INSERT INTO categories VALUES ('01','照片'),('02','截图'),('03','插画'),('04','学习资料'),('05','其他');
CREATE TABLE ai_predictions(version INTEGER REFERENCES versions, pipeline TEXT, run INTEGER REFERENCES ai_runs,
 candidate TEXT REFERENCES categories, main_score REAL, confidence REAL CHECK(confidence BETWEEN 0 AND 1),
 status TEXT NOT NULL, description TEXT, evidence TEXT NOT NULL, second TEXT, 
 PRIMARY KEY(version,pipeline));
CREATE TABLE tags(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE);
CREATE TABLE image_tags(version INTEGER,pipeline TEXT, tag INTEGER REFERENCES tags,
 decision TEXT, score REAL, confidence REAL CHECK(confidence BETWEEN 0 AND 1), status TEXT,
 PRIMARY KEY(version,pipeline,tag),FOREIGN KEY(version,pipeline) REFERENCES ai_predictions);
CREATE TABLE features(version INTEGER REFERENCES versions, encoder TEXT, dimensions INTEGER,
 vector BLOB NOT NULL, PRIMARY KEY(version,encoder), CHECK(length(vector)=4*dimensions));
CREATE INDEX ai_by_status ON ai_predictions(status);
PRAGMA user_version=2;
COMMIT;
