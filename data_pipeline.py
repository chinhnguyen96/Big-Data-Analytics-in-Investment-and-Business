"""Olist PySpark ETL for the Streamlit dashboard."""
import argparse
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = Path(os.getenv('OLIST_RAW_DIR', str(ROOT / 'data/raw'))).resolve()
PROCESSED = Path(os.getenv('OLIST_DATA_DIR', str(ROOT / 'data/processed'))).resolve()
FILES = {
    'orders': ('olist_orders_dataset.csv', ['order_id','customer_id','order_status','order_purchase_timestamp','order_delivered_customer_date','order_estimated_delivery_date']),
    'customers': ('olist_customers_dataset.csv', ['customer_id','customer_unique_id','customer_state']),
    'items': ('olist_order_items_dataset.csv', ['order_id','order_item_id','product_id','price']),
    'products': ('olist_products_dataset.csv', ['product_id','product_category_name']),
    'reviews': ('olist_order_reviews_dataset.csv', ['order_id','review_score']),
    'categories': ('product_category_name_translation.csv', ['product_category_name','product_category_name_english']),
}


def run_pipeline(force=False, raw_dir=RAW, output_dir=PROCESSED):
    raw_dir, output_dir = Path(raw_dir).resolve(), Path(output_dir).resolve()
    outputs = [output_dir / name for name in ('fact_orders.parquet','fact_order_items.parquet')]
    if not force and all(p.exists() for p in outputs):
        print('Processed data already exists; skipping ETL.')
        return outputs
    missing = [str(raw_dir / name) for name, _ in FILES.values() if not (raw_dir / name).is_file()]
    if missing:
        raise FileNotFoundError('Missing raw CSV files:\n' + '\n'.join(missing))
    from pyspark.sql import SparkSession, functions as F
    spark = (SparkSession.builder.appName('OlistETL').master(os.getenv('SPARK_MASTER','local[2]'))
             .config('spark.sql.shuffle.partitions','8').config('spark.sql.session.timeZone','UTC')
             .config('spark.driver.memory',os.getenv('SPARK_DRIVER_MEMORY','1g')).getOrCreate())
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        tables = {}
        for key, (filename, columns) in FILES.items():
            df = (spark.read.option('header',True).option('multiLine',True)
                  .option('escape','"').csv(str(raw_dir / filename)))
            absent = set(columns) - set(df.columns)
            if absent:
                raise ValueError(f'{filename}: missing columns {sorted(absent)}')
            total = df.count()
            df = df.dropDuplicates().cache()
            clean = df.count()
            nulls = df.agg(*[F.sum(F.when(F.col(c).isNull() | (F.trim(F.col(c)) == ''),1).otherwise(0)).alias(c) for c in columns]).first().asDict()
            print(f'{key}: rows={total}, duplicates={total-clean}, missing={nulls}')
            tables[key] = df

        def check_key(df, keys, label):
            condition = F.lit(False)
            for key in keys:
                condition = condition | F.col(key).isNull() | (F.trim(F.col(key).cast('string')) == '')
            if df.filter(condition).limit(1).count() or df.groupBy(*keys).count().filter(F.col('count') > 1).limit(1).count():
                raise ValueError(f'{label}: null or duplicate key {keys}')

        orders = tables['orders'].select(*FILES['orders'][1])
        customers = tables['customers'].select(*FILES['customers'][1])
        products = tables['products'].select(*FILES['products'][1])
        categories = tables['categories'].select(*FILES['categories'][1])
        items = tables['items'].select(*FILES['items'][1]).withColumn('order_item_id',F.col('order_item_id').cast('int')).withColumn('price',F.col('price').cast('decimal(18,2)'))
        for df, keys, label in [(orders,['order_id'],'orders'),(customers,['customer_id'],'customers'),(products,['product_id'],'products'),(categories,['product_category_name'],'categories'),(items,['order_id','order_item_id'],'items')]:
            check_key(df,keys,label)
        if items.filter(F.col('price').isNull() | (F.col('price') < 0)).limit(1).count():
            raise ValueError('Invalid item prices; inspect raw data before calculating revenue.')
        if items.join(orders.select('order_id'),'order_id','left_anti').limit(1).count():
            raise ValueError('Items contain unknown order IDs.')
        if orders.join(customers.select('customer_id'),'customer_id','left_anti').limit(1).count():
            raise ValueError('Orders contain unknown customer IDs.')
        fact_items = (items.join(products,'product_id','left').join(categories,'product_category_name','left')
                      .select('order_id','order_item_id','product_category_name_english','price')
                      .fillna({'product_category_name_english':'Unknown'}).cache())
        revenue = fact_items.groupBy('order_id').agg(F.sum('price').alias('order_revenue'))
        reviews = (tables['reviews'].withColumn('review_score',F.col('review_score').cast('double'))
                   .filter(F.col('review_score').between(1,5)).groupBy('order_id').agg(F.avg('review_score').alias('review_score')))
        for col in ['order_purchase_timestamp','order_delivered_customer_date','order_estimated_delivery_date']:
            orders = orders.withColumn(col,F.to_timestamp(col,'yyyy-MM-dd HH:mm:ss'))
        if orders.filter(F.col('order_purchase_timestamp').isNull()).limit(1).count():
            raise ValueError('Invalid purchase timestamp.')
        delivered = F.col('order_status') == 'delivered'
        days = F.datediff('order_delivered_customer_date','order_purchase_timestamp')
        fact_orders = (orders.join(customers,'customer_id','left').join(revenue,'order_id','left').join(reviews,'order_id','left')
            .withColumn('delivery_days',F.when(delivered & (days >= 0),days))
            .withColumn('is_late',F.when(delivered & F.col('order_delivered_customer_date').isNotNull() & F.col('order_estimated_delivery_date').isNotNull(),(F.to_date('order_delivered_customer_date') > F.to_date('order_estimated_delivery_date')).cast('int')))
            .select('order_id','customer_unique_id','customer_state','order_purchase_timestamp','order_status','order_revenue','delivery_days','is_late','review_score').cache())
        check_key(fact_orders,['order_id'],'fact_orders')
        check_key(fact_items,['order_id','order_item_id'],'fact_order_items')
        if fact_orders.count() != orders.count() or fact_items.count() != items.count():
            raise ValueError('Join changed row counts.')
        delivered_orders = fact_orders.filter(delivered)
        if delivered_orders.filter(F.col('order_revenue').isNull()).limit(1).count():
            raise ValueError('Delivered orders without item revenue.')
        a = delivered_orders.agg(F.sum('order_revenue')).first()[0]
        b = fact_items.join(delivered_orders.select('order_id'),'order_id','inner').agg(F.sum('price')).first()[0]
        if a is None or a != b:
            raise ValueError(f'Revenue reconciliation failed: {a} vs {b}')
        print(f'Revenue reconciliation passed: BRL {a}')
        with tempfile.TemporaryDirectory(dir=output_dir) as tmp:
            staged = []
            for df, target in zip([fact_orders,fact_items],outputs):
                folder = Path(tmp) / target.name
                df.coalesce(1).write.mode('overwrite').option('compression','snappy').parquet(str(folder))
                staged.append(next(folder.glob('part-*.parquet')))
            for source,target in zip(staged,outputs):
                if target.is_dir():
                    shutil.rmtree(target)
                os.replace(source,target)
                print(f'Exported {target}: {target.stat().st_size / 1024**2:.2f} MiB')
        return outputs
    finally:
        spark.stop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force',action='store_true')
    parser.add_argument('--raw-dir',type=Path,default=RAW)
    parser.add_argument('--output-dir',type=Path,default=PROCESSED)
    args = parser.parse_args()
    run_pipeline(args.force,args.raw_dir,args.output_dir)
