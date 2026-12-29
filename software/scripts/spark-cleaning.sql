-- 我先按设备上报的质量标记分组计数。
SELECT quality, COUNT(*) FROM raw GROUP BY quality;
-- 我建一个临时视图，保留原数据并记录排除原因。
CREATE OR REPLACE TEMP VIEW checked AS
SELECT *, CASE
  -- 我先筛出质量标记无效的记录。
  WHEN quality <> 'VALID' THEN 'quality'
  -- 我再找出字段格式有误的记录。
  WHEN malformed THEN 'malformed'
  -- 我只排除超出传感器量程的读数，保留量程内的异常值。
  WHEN out_of_range THEN 'range'
END AS initial FROM raw;
-- 我执行去重和冲突检查，并查看分类计数。
source publish.sql;
-- 我退出 Spark SQL，由工位脚本提交结果。
quit;
