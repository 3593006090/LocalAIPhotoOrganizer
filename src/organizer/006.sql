BEGIN IMMEDIATE;
CREATE TABLE schemes(
 id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
 revision INTEGER NOT NULL, settings TEXT NOT NULL CHECK(json_valid(settings)));
INSERT INTO schemes(name,revision,settings) VALUES('五类预设',1,
 '{"model":"siglip","labels":[{"name":"照片","hint":"相机拍摄的真实画面","path":"照片"},{"name":"截图","hint":"屏幕界面或聊天窗口","path":"截图"},{"name":"插画","hint":"手绘或数字插画","path":"插画"},{"name":"学习资料","hint":"学习笔记或技术图表","path":"学习资料"},{"name":"其他","hint":"明确属于以上类型外的内容，例如表情包或梗图","path":"其他"}]}');
CREATE TABLE suggestions(
 run INTEGER REFERENCES ai_runs, version INTEGER REFERENCES versions,
 evidence TEXT NOT NULL CHECK(json_valid(evidence)), recommended TEXT,
 PRIMARY KEY(run,version));
CREATE TABLE decisions(
 version INTEGER PRIMARY KEY REFERENCES versions, run INTEGER REFERENCES ai_runs,
 state TEXT NOT NULL CHECK(state IN ('pending','skipped','confirmed','failed')),
 selected TEXT NOT NULL DEFAULT '[]', destination TEXT, target INTEGER REFERENCES tags,
 additions TEXT NOT NULL DEFAULT '[]', stamp TEXT NOT NULL,
 CHECK((state='confirmed')=(destination IS NOT NULL AND target IS NOT NULL)));
CREATE INDEX decision_group ON decisions(state,destination);
CREATE INDEX decision_run ON decisions(run,version);
CREATE INDEX file_version ON files(version);
CREATE INDEX event_lookup ON operation_events(op,state);
PRAGMA user_version=6;
