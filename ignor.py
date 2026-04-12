import pandas as pd
from sqlalchemy import create_engine, text
import datetime
import os
import time
import logging
import csv
from io import StringIO
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'OriginalData'

LOG_FILE = BASE_DIR / 'import_performance.log'
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8', mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

DB_URI = 'postgresql+psycopg2://cs307:cs307@localhost:5555/cs307_db'
engine = create_engine(DB_URI)

def psql_insert_copy(table, conn, keys, data_iter):
    dbapi_conn = conn.connection
    with dbapi_conn.cursor() as cur:
        s_buf = StringIO()
        writer = csv.writer(s_buf)
        writer.writerows(data_iter)
        s_buf.seek(0)
        columns = ', '.join('"{}"'.format(k) for k in keys)
        table_name = '{}.{}'.format(table.schema, table.name) if table.schema else table.name
        sql = 'COPY {} ({}) FROM STDIN WITH CSV'.format(table_name, columns)
        cur.copy_expert(sql=sql, file=s_buf)

def main():
    total_start = time.perf_counter()
    logger.info("==================================================")
    logger.info(f"导入任务开始 | 模式: PostgreSQL 极速 COPY | 数据源: {DATA_DIR}")

    # 1. 读取校验数据
    step1_start = time.perf_counter()
    logger.info("步骤 1/3: 正在拉取数据库校验数据 (航司、机场)...")
    with engine.connect() as conn:
        airline_db = pd.read_sql(text('SELECT id as airline_id, name as airline_name FROM airline'), conn)
        airport_db = pd.read_sql(text('SELECT iata_code FROM airport'), conn)
    valid_airlines = set(airline_db['airline_name'])
    valid_airports = set(airport_db['iata_code'])
    logger.info(f"步骤 1/3 完成 | 耗时: {time.perf_counter() - step1_start:.2f}秒")

    # 2. 筛查脏数据
    step2_start = time.perf_counter()
    logger.info("步骤 2/3: 正在校验机票数据合法性...")
    file_path = BASE_DIR / 'tickets_data_1000000.csv'
    tickets_df = pd.read_csv(file_path, keep_default_na=False, encoding='utf-8')
    raw_count = len(tickets_df)

    invalid_tickets_mask = (~tickets_df['airline_name'].isin(valid_airlines)) | (~tickets_df['source_code'].isin(valid_airports)) | (~tickets_df['destination_code'].isin(valid_airports))
    invalid_tickets = tickets_df[invalid_tickets_mask]
    if not invalid_tickets.empty:
        invalid_tickets.to_csv('invalid_tickets.csv', index=False, encoding='utf-8-sig')
        logger.warning(f"数据校验警告: 拦截到 {len(invalid_tickets)} 条无效记录，已导出至 invalid_tickets.csv。")
    
    tickets_df = tickets_df[~invalid_tickets_mask]
    clean_count = len(tickets_df)
    logger.info(f"步骤 2/3 完成 | 原始行数: {raw_count} | 有效行数: {clean_count} | 耗时: {time.perf_counter() - step2_start:.2f}秒")

    # 3. 拆分入库
    logger.info("步骤 3/3: 正在处理时间数据并使用 COPY 模式入库...")
    
    # Route表
    route_start = time.perf_counter()
    route_df = tickets_df[['number', 'airline_name', 'source_code', 'destination_code']].drop_duplicates()
    route_df = route_df.merge(airline_db, on='airline_name', how='left')
    route_insert = route_df[['number', 'airline_id', 'source_code', 'destination_code']].copy()
    route_insert.rename(columns={'number': 'flight_number', 'source_code': 'source_airport_code', 'destination_code': 'destination_airport_code'}, inplace=True)
    
    route_count = len(route_insert)
    logger.info(f"正在写入表: flight_route (待入库记录: {route_count} 条)...")
    route_insert.to_sql('flight_route', con=engine, if_exists='append', index=False, method=psql_insert_copy)
    route_time = time.perf_counter() - route_start
    logger.info(f"表 flight_route 写入完成 | 耗时: {route_time:.2f}秒 | 吞吐量: {route_count/route_time if route_time>0 else 0:.0f} 行/秒")

    # Ticket表时间计算
    calc_start = time.perf_counter()
    with engine.connect() as conn:
        route_db = pd.read_sql(text('SELECT route_id, flight_number, source_airport_code, destination_airport_code FROM flight_route'), conn)
    ticket_merged = tickets_df.merge(route_db, left_on=['number', 'source_code', 'destination_code'], right_on=['flight_number', 'source_airport_code', 'destination_airport_code'], how='inner')
    ticket_merged['departure_date'] = pd.to_datetime(ticket_merged['date']).dt.date
    ticket_merged['is_next_day'] = ticket_merged['arrival_time'].astype(str).str.contains(r'\+1')
    ticket_merged['dep_time_clean'] = ticket_merged['departure_time'].astype(str).str.extract(r'(\d{1,2}:\d{2})')[0]
    ticket_merged['arr_time_clean'] = ticket_merged['arrival_time'].astype(str).str.extract(r'(\d{1,2}:\d{2})')[0]
    ticket_merged['departure_time_obj'] = pd.to_datetime(ticket_merged['dep_time_clean'], format='%H:%M').dt.time
    ticket_merged['arrival_time_obj'] = pd.to_datetime(ticket_merged['arr_time_clean'], format='%H:%M').dt.time
    
    def calculate_arrival_date(row):
        dep_d = row['departure_date']
        if row['is_next_day'] or row['arrival_time_obj'] < row['departure_time_obj']:
            return dep_d + datetime.timedelta(days=1)
        return dep_d
    
    ticket_merged['arrival_date'] = ticket_merged.apply(calculate_arrival_date, axis=1)
    ticket_merged['departure_time'] = ticket_merged['departure_time_obj'].apply(lambda x: x.strftime('%H:%M:%S'))
    ticket_merged['arrival_time'] = ticket_merged['arrival_time_obj'].apply(lambda x: x.strftime('%H:%M:%S'))
    ticket_insert = ticket_merged[['route_id', 'departure_date', 'departure_time', 'arrival_date', 'arrival_time', 'business_price', 'business_remain', 'economy_price', 'economy_remain']]
    logger.info(f"时间跨日计算处理完成 | 耗时: {time.perf_counter() - calc_start:.2f}秒")

    # Ticket表入库
    ticket_start = time.perf_counter()
    ticket_count = len(ticket_insert)
    logger.info(f"正在写入表: flight_ticket (待入库记录: {ticket_count} 条)...")
    ticket_insert.to_sql('flight_ticket', con=engine, if_exists='append', index=False, method=psql_insert_copy)
    ticket_time = time.perf_counter() - ticket_start
    logger.info(f"表 flight_ticket 写入完成 | 耗时: {ticket_time:.2f}秒 | 吞吐量: {ticket_count/ticket_time if ticket_time>0 else 0:.0f} 行/秒")

    logger.info(f"导入任务成功结束 | 总计有效记录: {clean_count} | 全局总耗时: {time.perf_counter() - total_start:.2f}秒")
    logger.info("==================================================\n")

if __name__ == "__main__":
    main()