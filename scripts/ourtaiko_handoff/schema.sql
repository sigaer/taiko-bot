-- taiko-bot 交给 OurTaiko 的曲库与成绩表。
-- 由 scripts/ourtaiko_handoff/model.py 生成，不要手改；迁移文件里自带同一份建表语句。

CREATE SCHEMA IF NOT EXISTS taiko_bot;

CREATE TABLE IF NOT EXISTS taiko_bot.song (
    id bigint NOT NULL,
    ourtaiko_id text UNIQUE,
    title text NOT NULL,
    title_jp text,
    subtitle text,
    category text,
    bpm text,
    arcade_status smallint NOT NULL CHECK (arcade_status BETWEEN 0 AND 2),
    PRIMARY KEY (id)
);
COMMENT ON TABLE taiko_bot.song IS '曲目。一行一首歌，编号稳定、不复用。';
COMMENT ON COLUMN taiko_bot.song.id IS 'taiko-bot 曲目编号。街机曲沿用街机曲目编号，非街机曲从 100000 起。';
COMMENT ON COLUMN taiko_bot.song.ourtaiko_id IS 'OurTaiko 曲目 ID（32 位十六进制）。空表示 OurTaiko 没有这首歌。';
COMMENT ON COLUMN taiko_bot.song.title IS '标题（中文区显示名）。';
COMMENT ON COLUMN taiko_bot.song.title_jp IS '日文标题。';
COMMENT ON COLUMN taiko_bot.song.subtitle IS '副标题。';
COMMENT ON COLUMN taiko_bot.song.category IS '分类，如 流行音乐、动漫音乐、南梦宫原创音乐。';
COMMENT ON COLUMN taiko_bot.song.bpm IS 'BPM。变速曲是区间，如 132-180，所以是文本。';
COMMENT ON COLUMN taiko_bot.song.arcade_status IS '国服街机状态：0 在架，1 已下架，2 街机没有。';

CREATE TABLE IF NOT EXISTS taiko_bot.chart (
    id bigint NOT NULL,
    song_id bigint NOT NULL REFERENCES taiko_bot.song(id),
    course smallint NOT NULL CHECK (course BETWEEN 1 AND 5),
    side text NOT NULL CHECK (side IN ('single','p1','p2')),
    stars smallint NOT NULL CHECK (stars BETWEEN 1 AND 10),
    notes integer,
    rating_constant numeric,
    ourtaiko_difficulty_id integer UNIQUE,
    PRIMARY KEY (id),
    UNIQUE (song_id, course, side)
);
COMMENT ON TABLE taiko_bot.chart IS '谱面。一首歌的一个难度的一侧。';
COMMENT ON COLUMN taiko_bot.chart.id IS 'taiko-bot 谱面编号。';
COMMENT ON COLUMN taiko_bot.chart.song_id IS '所属曲目。';
COMMENT ON COLUMN taiko_bot.chart.course IS '难度：1 简单，2 普通，3 困难，4 鬼，5 里。';
COMMENT ON COLUMN taiko_bot.chart.side IS 'single 单人谱；p1、p2 双打谱的两侧。';
COMMENT ON COLUMN taiko_bot.chart.stars IS '星级 1-10。';
COMMENT ON COLUMN taiko_bot.chart.notes IS '音符数。只有单人谱有，未知为空。';
COMMENT ON COLUMN taiko_bot.chart.rating_constant IS 'taiko-bot 自算的定数。只有单人谱有，未定为空。';
COMMENT ON COLUMN taiko_bot.chart.ourtaiko_difficulty_id IS 'OurTaiko 难度 ID（曲目 difficulties[].id）。空表示 OurTaiko 没有这个难度。';

CREATE TABLE IF NOT EXISTS taiko_bot.song_external_id (
    namespace text NOT NULL CHECK (namespace IN ('legacy','nijiiro','official')),
    external_id text NOT NULL,
    song_id bigint NOT NULL REFERENCES taiko_bot.song(id),
    PRIMARY KEY (namespace, external_id)
);
CREATE INDEX IF NOT EXISTS song_external_id_song_id_idx ON taiko_bot.song_external_id (song_id);
COMMENT ON TABLE taiko_bot.song_external_id IS '曲目在其他体系里的编号，多对一指向曲目。';
COMMENT ON COLUMN taiko_bot.song_external_id.namespace IS 'legacy 曾用的旧曲目编号（原始成绩里可能出现）；nijiiro ニジイロ版曲目编号；official 官方曲目代号。';
COMMENT ON COLUMN taiko_bot.song_external_id.external_id IS '该体系里的编号。';
COMMENT ON COLUMN taiko_bot.song_external_id.song_id IS '对应的曲目。';

CREATE TABLE IF NOT EXISTS taiko_bot.player (
    id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('real','manual')),
    region text NOT NULL CHECK (region IN ('cn','overseas','unknown')),
    data_source text,
    ourtaiko_user_id text,
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS player_ourtaiko_user_id_idx ON taiko_bot.player (ourtaiko_user_id);
COMMENT ON TABLE taiko_bot.player IS '成绩账号。一行一个游戏账号，不是 OurTaiko 用户。';
COMMENT ON COLUMN taiko_bot.player.id IS '账号标识：国服是鼓众广场 ID，海外是 Hiroba 太鼓番，手动账号是 taiko-bot 生成的编号。';
COMMENT ON COLUMN taiko_bot.player.kind IS 'real 游戏账号；manual 玩家手动录入的账号。';
COMMENT ON COLUMN taiko_bot.player.region IS 'cn 国服，overseas 海外，unknown 未知。';
COMMENT ON COLUMN taiko_bot.player.data_source IS '成绩取得方式：wahlap、hiroba、manual、legacy（早期导入）。未记录为空。';
COMMENT ON COLUMN taiko_bot.player.ourtaiko_user_id IS '账号归属的 OurTaiko 用户。空表示尚未认领；一个用户可以有多个账号。';

CREATE TABLE IF NOT EXISTS taiko_bot.chart_score (
    player_id text NOT NULL REFERENCES taiko_bot.player(id),
    chart_id bigint NOT NULL REFERENCES taiko_bot.chart(id),
    crown smallint NOT NULL CHECK (crown BETWEEN 0 AND 3),
    best_score_rank smallint,
    high_score integer,
    good_cnt integer,
    ok_cnt integer,
    ng_cnt integer,
    combo_cnt integer,
    pound_cnt integer,
    stage_cnt integer,
    clear_cnt integer,
    full_combo_cnt integer,
    dondaful_combo_cnt integer,
    highscore_at timestamp,
    updated_at timestamp,
    PRIMARY KEY (player_id, chart_id)
);
CREATE INDEX IF NOT EXISTS chart_score_chart_id_idx ON taiko_bot.chart_score (chart_id);
COMMENT ON TABLE taiko_bot.chart_score IS '当前成绩。一个账号在一张谱面上的最好成绩与累计次数。';
COMMENT ON COLUMN taiko_bot.chart_score.player_id IS '成绩账号。';
COMMENT ON COLUMN taiko_bot.chart_score.chart_id IS '谱面。';
COMMENT ON COLUMN taiko_bot.chart_score.crown IS '皇冠：0 未通关，1 通关，2 全连，3 全良。';
COMMENT ON COLUMN taiko_bot.chart_score.best_score_rank IS '最高评价徽章：2 白，3 铜，4 银，5 金，6 粉，7 紫，8 彩虹；0 和 1 表示没有徽章。';
COMMENT ON COLUMN taiko_bot.chart_score.high_score IS '最高分。';
COMMENT ON COLUMN taiko_bot.chart_score.good_cnt IS '最高分那次的良数。';
COMMENT ON COLUMN taiko_bot.chart_score.ok_cnt IS '最高分那次的可数。';
COMMENT ON COLUMN taiko_bot.chart_score.ng_cnt IS '最高分那次的不可数。';
COMMENT ON COLUMN taiko_bot.chart_score.combo_cnt IS '最高分那次的最大连段。';
COMMENT ON COLUMN taiko_bot.chart_score.pound_cnt IS '最高分那次的连打数。';
COMMENT ON COLUMN taiko_bot.chart_score.stage_cnt IS '累计游玩次数。';
COMMENT ON COLUMN taiko_bot.chart_score.clear_cnt IS '累计通关次数。Hiroba 账号不提供次数，以 crown 为准。';
COMMENT ON COLUMN taiko_bot.chart_score.full_combo_cnt IS '累计全连次数。';
COMMENT ON COLUMN taiko_bot.chart_score.dondaful_combo_cnt IS '累计全良次数。';
COMMENT ON COLUMN taiko_bot.chart_score.highscore_at IS '取得最高分的时间。来源未带时区，taiko-bot 按 Asia/Shanghai 解读。';
COMMENT ON COLUMN taiko_bot.chart_score.updated_at IS '这条成绩最近一次变化的时间，时区同上。';
