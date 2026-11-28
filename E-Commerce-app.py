# 1. Import libraries
import streamlit as st
import pandas as pd
import plotly.express as px
import os
from pathlib import Path

from data_pipeline import run_pipeline, RAW, PROCESSED

# 2. Page configuration
st.set_page_config(
    page_title="Olist E-Commerce Analytics",
    page_icon="📊",
    layout="wide"
)



# ==========================================================
# DATA CONFIGURATION
# ==========================================================

ROOT = Path(__file__).resolve().parent

DATA = Path(
    os.getenv("OLIST_DATA_DIR", str(PROCESSED))
).expanduser().resolve()

DATA.mkdir(parents=True, exist_ok=True)

# Required columns
ORDER_COLS = [
    "order_id",
    "customer_unique_id",
    "customer_state",
    "order_purchase_timestamp",
    "order_status",
    "order_revenue",
    "delivery_days",
    "is_late",
    "review_score"
]

ITEM_COLS = [
    "order_id",
    "order_item_id",
    "product_category_name_english",
    "price"
]

# ==========================================================
# AUTOMATIC DATA PIPELINE
# ==========================================================

required_tables = [
    "fact_orders",
    "fact_order_items"
]

missing_tables = [
    name for name in required_tables
    if not (DATA / f"{name}.parquet").exists()
    and not (DATA / f"{name}.csv").exists()
]

if missing_tables:

    st.info("Initializing Olist PySpark Data Pipeline...")

    try:
        with st.spinner(
            "Processing Olist dataset using PySpark..."
        ):

            run_pipeline(
                force=False,
                raw_dir=RAW,
                output_dir=DATA
            )

        # Validate pipeline outputs
        remaining_tables = [
            name for name in required_tables
            if not (DATA / f"{name}.parquet").exists()
            and not (DATA / f"{name}.csv").exists()
        ]

        if remaining_tables:
            raise FileNotFoundError(
                f"Missing output tables: {remaining_tables}"
            )

        st.success(
            "Data pipeline completed successfully!"
        )

    except Exception as e:

        st.error(f"Data Pipeline Error: {e}")

        st.write("Raw directory:", str(RAW))
        st.write("Output directory:", str(DATA))

        st.stop()

@st.cache_data
def load_data(path):
    def read(name, cols):
        p = Path(path) / (name + '.parquet')
        c = Path(path) / (name + '.csv')
        df = pd.read_parquet(p) if p.exists() else pd.read_csv(c) if c.exists() else None
        if df is None: raise FileNotFoundError(f'Missing {p} or {c}')
        missing = set(cols) - set(df.columns)
        if missing: raise ValueError(f'{name}: missing columns {sorted(missing)}')
        return df[cols].copy()
    o, i = read('fact_orders', ORDER_COLS), read('fact_order_items', ITEM_COLS)
    if o.order_id.isna().any() or o.order_id.duplicated().any(): raise ValueError('fact_orders must have one non-null order_id per row')
    if i[['order_id','order_item_id']].isna().any().any() or i.duplicated(['order_id','order_item_id']).any(): raise ValueError('Duplicate or missing item keys')
    o['order_purchase_timestamp'] = pd.to_datetime(o.order_purchase_timestamp, errors='coerce')
    for c in ['order_revenue','delivery_days','is_late','review_score']: o[c] = pd.to_numeric(o[c], errors='coerce')
    i['price'] = pd.to_numeric(i.price, errors='coerce')
    o['customer_state'] = o.customer_state.fillna('Unknown')
    i['product_category_name_english'] = i.product_category_name_english.fillna('Unknown')
    o = o.loc[o.order_status.eq('delivered') & o.order_purchase_timestamp.notna()].copy()
    if o.empty: raise ValueError('No delivered orders with valid purchase dates')
    if o.order_revenue.isna().any() or i.loc[i.order_id.isin(o.order_id),'price'].isna().any(): raise ValueError('Missing revenue or item price in delivered orders')
    if not o.is_late.dropna().isin([0,1]).all(): raise ValueError('is_late must be 0, 1 or null')
    return o, i

def money(x): return f'R$ {x:,.2f}'
def pct(x): return 'N/A' if pd.isna(x) else f'{100*x:.2f}%'
def avg(x): return 'N/A' if pd.isna(x) else f'{x:.2f}'
def chart(fig):
    fig.update_layout(template='plotly_white', margin=dict(l=15,r=15,t=45,b=15), legend_title_text='')
    st.plotly_chart(fig, use_container_width=True)
def download(df, name):
    st.download_button('Download '+name, df.to_csv(index=False).encode('utf-8'), name+'.csv', 'text/csv', key=name)
def customer_table(df):
    return df.dropna(subset=['customer_unique_id']).groupby('customer_unique_id').agg(orders=('order_id','nunique'), revenue=('order_revenue','sum'), last_purchase=('order_purchase_timestamp','max')).reset_index()

st.title('Olist E-Commerce Analytics')
st.caption('Brazilian e-commerce | Delivered orders | BRL | PySpark processed data')
try: orders, items = load_data(str(DATA))
except Exception as e:
    st.error(str(e)); st.info(f'Expected input directory: {DATA}'); st.stop()

with st.sidebar:
    st.header('Navigation')
    page = st.radio('Select analysis', ['Executive Overview','Sales & Product','Customer Analytics','RFM Segmentation','Delivery & Satisfaction'])
    st.header('Global filters')
    start, end = orders.order_purchase_timestamp.min().date(), orders.order_purchase_timestamp.max().date()
    dates = st.date_input('Purchase date range', (start,end), min_value=start,max_value=end)
    states = sorted(orders.customer_state.unique())
    selected = st.multiselect('Customer state', states, default=states)
    if st.button('Reload processed data'):
        st.cache_data.clear(); st.rerun()
if len(dates)!=2: st.info('Select both dates.'); st.stop()
a,b = map(pd.Timestamp,dates)
df = orders.loc[orders.order_purchase_timestamp.ge(a) & orders.order_purchase_timestamp.lt(b+pd.Timedelta(days=1)) & orders.customer_state.isin(selected)].copy()
if df.empty: st.warning('No orders match the filters.'); st.stop()
lines = items.merge(df[['order_id','customer_state']], on='order_id', how='inner', validate='many_to_one')
if abs(lines.price.sum()-df.order_revenue.sum()) > max(0.01, len(df)*0.005): st.warning('Item revenue and order revenue do not reconcile. Check the PySpark output.')
df['month'] = df.order_purchase_timestamp.dt.to_period('M').astype(str)
monthly = df.groupby('month',as_index=False).agg(revenue=('order_revenue','sum'),orders=('order_id','nunique'))
monthly['aov'] = monthly.revenue/monthly.orders
customers = customer_table(df)
repeat = customers.orders.ge(2).mean()
revenue = df.order_revenue.sum()

if page == 'Executive Overview':
    st.header('Executive Overview')
    for c,(label,value) in zip(st.columns(5), [('Revenue',money(revenue)),('Orders',f'{len(df):,}'),('Customers',f'{len(customers):,}'),('AOV',money(revenue/len(df))),('Repeat rate',pct(repeat))]): c.metric(label,value)
    chart(px.line(monthly,x='month',y='revenue',markers=True,title='Monthly revenue'))
    l,r=st.columns(2)
    with l: chart(px.bar(monthly,x='month',y='orders',title='Monthly orders'))
    with r:
        region=df.groupby('customer_state',as_index=False).order_revenue.sum().nlargest(10,'order_revenue')
        chart(px.bar(region.sort_values('order_revenue'),x='order_revenue',y='customer_state',orientation='h',title='Top states by revenue'))
    peak=monthly.loc[monthly.revenue.idxmax()]
    st.subheader('Business insight')
    st.write(f"The highest observed monthly revenue is {money(peak.revenue)} in {peak.month}. Compare complete months before planning inventory or campaigns.")
    download(monthly,'monthly_sales')

elif page == 'Sales & Product':
    st.header('Sales & Product Performance')
    top_n=st.slider('Top categories',5,30,10)
    cats=lines.groupby('product_category_name_english',as_index=False).agg(revenue=('price','sum'),items=('order_item_id','count'),orders=('order_id','nunique')).sort_values('revenue',ascending=False)
    cats['share']=cats.revenue/cats.revenue.sum() if cats.revenue.sum() else 0
    cats['cumulative_share']=cats.share.cumsum()
    top=cats.head(top_n)
    chart(px.bar(top.sort_values('revenue'),x='revenue',y='product_category_name_english',orientation='h',title='Top categories by revenue'))
    l,r=st.columns(2)
    with l: chart(px.line(monthly,x='month',y='aov',markers=True,title='Average order value'))
    with r: chart(px.line(cats.reset_index(drop=True).assign(rank=range(1,len(cats)+1)),x='rank',y='cumulative_share',title='Revenue concentration (Pareto)'))
    st.dataframe(cats,use_container_width=True,hide_index=True)
    if not cats.empty: st.write(f"The leading category is {cats.iloc[0].product_category_name_english}, contributing {pct(cats.iloc[0].share)} of item revenue. Review concentration and inventory priorities.")
    download(cats,'category_performance')

elif page == 'Customer Analytics':
    st.header('Customer Analytics')
    for c,(label,value) in zip(st.columns(3), [('Unique customers',f'{len(customers):,}'),('Repeat customers',f'{customers.orders.ge(2).sum():,}'),('Repeat purchase rate',pct(repeat))]): c.metric(label,value)
    if customers.empty: st.warning('No valid customer identifiers.'); st.stop()
    customers['type']=customers.orders.ge(2).map({True:'Repeat',False:'One-time'})
    summary=customers.groupby('type',as_index=False).agg(customers=('customer_unique_id','count'),revenue=('revenue','sum'))
    l,r=st.columns(2)
    with l: chart(px.pie(summary,names='type',values='customers',title='Customer composition',hole=.45))
    with r: chart(px.bar(summary,x='type',y='revenue',title='Revenue by customer type'))
    frequency=customers.groupby('orders').size().reset_index(name='customers')
    chart(px.bar(frequency,x='orders',y='customers',title='Purchase frequency distribution'))
    st.write('Repeat rate is measured within the selected period and states, not lifetime retention. Consider targeted second-purchase campaigns and validate their effectiveness.')
    download(customers,'customer_metrics')

elif page == 'RFM Segmentation':
    st.header('RFM Segmentation')
    st.caption('Fixed historical snapshot: all delivered orders in the dataset. Date filter does not apply to RFM; state filter uses each customer’s latest observed state.')
    rfm=customer_table(orders)
    if rfm.empty: st.warning('No valid customer identifiers.'); st.stop()
    ref=orders.order_purchase_timestamp.max().normalize()+pd.Timedelta(days=1)
    rfm['recency']=(ref-rfm.last_purchase.dt.normalize()).dt.days
    rfm=rfm.rename(columns={'orders':'frequency','revenue':'monetary'})
    # Percentile scores preserve ties; tied values can leave some scores unused.
    for col,asc,score in [('recency',False,'R'),('frequency',True,'F'),('monetary',True,'M')]:
        rfm[score]=(rfm[col].rank(method='average',pct=True,ascending=asc)*5).apply(lambda x: max(1,min(5,math.ceil(x))))
    rfm['segment']='Regular / Other'
    rfm.loc[rfm.R.le(2),'segment']='At Risk / Inactive'
    rfm.loc[rfm.R.ge(4)&rfm.frequency.eq(1),'segment']='Recent One-time'
    rfm.loc[rfm.R.ge(3)&rfm.frequency.ge(2),'segment']='Repeat Customers'
    rfm.loc[rfm.R.ge(4)&rfm.frequency.ge(2)&rfm.M.ge(4),'segment']='Champions'
    latest=orders.sort_values(['order_purchase_timestamp','order_id']).drop_duplicates('customer_unique_id',keep='last')[['customer_unique_id','customer_state']]
    rfm=rfm.merge(latest,on='customer_unique_id',how='left',validate='one_to_one')
    rfm=rfm[rfm.customer_state.isin(selected)]
    st.caption(f'Reference date: {ref.date()}')
    summary=rfm.groupby('segment',as_index=False).agg(customers=('customer_unique_id','count'),revenue=('monetary','sum'),avg_recency=('recency','mean'),avg_frequency=('frequency','mean'))
    l,r=st.columns(2)
    with l: chart(px.bar(summary,x='segment',y='customers',title='Customers by segment'))
    with r: chart(px.bar(summary,x='segment',y='revenue',title='Revenue by segment'))
    st.dataframe(summary,hide_index=True,use_container_width=True)
    st.write('Suggested actions: reward Champions, encourage Recent One-time customers to buy again, and test win-back campaigns for At Risk customers. Segments are heuristic, not predicted churn.')
    download(rfm,'rfm_segments')

else:
    st.header('Delivery & Customer Satisfaction')
    valid=df[df.is_late.isin([0,1])].copy()
    for c,(label,value) in zip(st.columns(4), [('Late delivery rate',pct(valid.is_late.mean())),('Avg delivery days',avg(df.delivery_days.mean())),('Avg review score',avg(df.review_score.mean())),('Orders with known delivery status',f'{len(valid):,}')]): c.metric(label,value)
    valid['delivery_status']=valid.is_late.map({0:'On time',1:'Late'})
    summary=valid.groupby('delivery_status',as_index=False).agg(orders=('order_id','count'),avg_review=('review_score','mean'),reviewed_orders=('review_score','count'))
    l,r=st.columns(2)
    with l: chart(px.bar(summary,x='delivery_status',y='orders',title='Delivery status'))
    with r: chart(px.bar(summary,x='delivery_status',y='avg_review',title='Review score by delivery status',range_y=[0,5]))
    trend=valid.groupby('month',as_index=False).is_late.mean()
    chart(px.line(trend,x='month',y='is_late',markers=True,title='Monthly late delivery rate'))
    st.dataframe(summary,use_container_width=True,hide_index=True)
    st.write('Compare review scores for late and on-time orders. An observed difference is an association, not proof of causation. Missing delivery or review information is excluded from the corresponding metric.')
    download(summary,'delivery_performance')

st.divider()
st.caption('Academic project | Olist public dataset (2016–2018) | Results are historical, not current market estimates.')
