"""Local Spark DataFrame cleaning used by the competition workstation."""
import json

from pyspark.sql import SparkSession, Window, functions as F
from pyspark.sql.types import ArrayType, BooleanType, DoubleType, IntegerType, StringType, StructField, StructType

from .batch_analysis import BOUNDS
from .spark_snapshot import VALUES, normalize_samples


def mark_exclusions(frame):
    """Assign the same priority and duplicate semantics as the server."""
    # BEGIN LIVE SPARK 1
    malformed = F.col('boolean_value')
    for field in VALUES:
        malformed = malformed | F.col(field).isNull()
    outside = F.lit(False)
    for field, (minimum, maximum) in BOUNDS.items():
        outside = outside | ~F.col(field).between(minimum, maximum)
    initial = (F.when(F.col('quality') != 'VALID', 'quality')
               .when(malformed, 'malformed').when(outside, 'range'))
    # END LIVE SPARK 1
    frame = frame.withColumn('initial', initial)
    candidate = F.col('initial').isNull() & (F.col('message_id') != '')
    identity = Window.partitionBy('device_code', 'message_id')
    order = identity.orderBy('position').rowsBetween(Window.unboundedPreceding, Window.currentRow)
    # BEGIN LIVE SPARK 2
    conflict = F.lit(False)
    for field in VALUES:
        value = F.when(candidate, F.col(field))
        conflict = conflict | (F.min(value).over(identity) != F.max(value).over(identity))
    seen = F.sum(F.when(candidate, 1).otherwise(0)).over(order)
    reason = F.coalesce('initial', F.when(candidate & conflict, 'conflict')
                        .when(candidate & (seen > 1), 'duplicate'))
    return frame.select('position', reason.alias('reason'))
    # END LIVE SPARK 2


class SparkCleaner:
    def __init__(self):
        self.spark = (SparkSession.builder.master('local[2]').appName('MushroomBatchCleaning')
                      .config('spark.ui.enabled', 'false')
                      .config('spark.driver.host', '127.0.0.1')
                      .config('spark.driver.bindAddress', '127.0.0.1')
                      .config('spark.sql.shuffle.partitions', '2').getOrCreate())
        self.spark.sparkContext.setLogLevel('ERROR')
        print(f'清洗引擎 | Spark {self.spark.version} | {self.spark.sparkContext.master}')

    def __call__(self, rows):
        frame, records = normalize_samples(rows)
        schema = StructType([StructField('position', IntegerType()), StructField('message_id', StringType()),
                             StructField('device_code', StringType()), StructField('quality', StringType()),
                             StructField('boolean_value', BooleanType()),
                             *[StructField(field, DoubleType()) for field in VALUES]])
        # Local JSON enters the JVM as a literal, so this query does not need Python workers.
        spark_rows = self.spark.range(1).select(F.explode(F.from_json(F.lit(json.dumps(records)), ArrayType(schema))).alias('row')).select('row.*')
        decisions = mark_exclusions(spark_rows).orderBy('position').collect()
        rejected = [{'key': frame.at[row.position, 'key'], 'reason': row.reason} for row in decisions if row.reason]
        kept = frame.loc[[row.position for row in decisions if row.reason is None]].sort_values(['captured_at', 'key'])
        return kept, rejected
