import pandas as pd
from sqlalchemy import create_engine, text
import datetime
import hashlib
import os
from pathlib import Path
from sqlalchemy.dialects.postgresql.base import PGDialect  # <-- 新增这一行
PGDialect._get_server_version_info = lambda *args, **kwargs: (9, 2, 0)  # <-- 新增这一行
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'OriginalData'
#DB_URI = 'postgresql+psycopg2://postgres:5113683xyz%40A@localhost:5432/project1'
#DB_URI = 'postgresql+psycopg2://gaussdb:123456%40Xyz@localhost:8888/postgres'
DB_URI = 'mysql+pymysql://root:123456%40Xyz@localhost:33006/cs307'
engine = create_engine(DB_URI)

REGION_MAPPING = {
    'Hong Kong': 'Hong Kong',
    'Hong Kong SAR of China': 'Hong Kong',
    'DRAGON': 'Hong Kong',
    'Macao': 'Macao',
    'Macau': 'Macao',
    'Republic of Korea': 'South Korea',
    'South Korea': 'South Korea',
    'North Korea': 'North Korea',
    'Taiwan': 'Taiwan',
    'China': 'China'
}

def clean_region_name(region_str):
    if pd.isna(region_str):
        return None
    return REGION_MAPPING.get(region_str.strip(), region_str.strip())

def generate_default_password():
    return hashlib.sha256('123456'.encode()).hexdigest()

def main():
    print(f"开始从 '{DATA_DIR}' 文件夹读取并执行数据导入...\n")

    print("1/6 正在导入 地区表 (region)...")
    file_path = DATA_DIR / 'region.csv'
    region_df = pd.read_csv(file_path, keep_default_na=False, encoding='utf-8')
    region_df.rename(columns={'code': 'region_code', 'name': 'region_name'}, inplace=True)
    region_df.drop_duplicates(subset=['region_name'], inplace=True)
    
    region_df[['region_code', 'region_name']].to_sql('region', con=engine, if_exists='append', index=False)

    with engine.connect() as conn:
        valid_regions_df = pd.read_sql(text('SELECT id, region_name FROM region'), conn)
    region_name_to_id = dict(zip(valid_regions_df['region_name'], valid_regions_df['id']))

    print("2/6 正在导入 乘客表 (account, passenger, link)...")
    file_path = DATA_DIR / 'passenger.csv'
    passenger_raw = pd.read_csv(file_path,keep_default_na=False, encoding='utf-8')
    
    # A. 构建并导入 User Account
    account_df = pd.DataFrame()
    account_df['username'] = 'user_' + passenger_raw['id'].astype(str)
    account_df['password_hash'] = generate_default_password()
    account_df['phone_number'] = passenger_raw['mobile_number'].astype(str)
    account_df.to_sql('user_account', con=engine, if_exists='append', index=False)
    
    # B. 构建并导入 Passenger
    passenger_df = pd.DataFrame()
    passenger_df['name'] = passenger_raw['name']
    passenger_df['gender'] = passenger_raw['gender']
    passenger_df['age'] = passenger_raw['age']
    passenger_df['contact_phone'] = passenger_raw['mobile_number'].astype(str)
    passenger_df.to_sql('passenger', con=engine, if_exists='append', index=False)
    
    # C. 构建并导入 Link 表 
    with engine.connect() as conn:
        account_db = pd.read_sql(text('SELECT account_id, phone_number FROM user_account'), conn)
        passenger_db = pd.read_sql(text('SELECT passenger_id, contact_phone FROM passenger'), conn)
    
    # 利用手机号，将新生成的 account_id 和 passenger_id 匹配起来
    link_merged = account_db.merge(passenger_db, left_on='phone_number', right_on='contact_phone', how='inner')
    
    link_df = pd.DataFrame()
    link_df['account_id'] = link_merged['account_id']
    link_df['passenger_id'] = link_merged['passenger_id']
    link_df['is_self'] = True 
    link_df.to_sql('account_passenger_link', con=engine, if_exists='append', index=False)

    print("3/6 正在清洗并导入 航司表 (airline)...")
    file_path = DATA_DIR / 'airline.csv'
    airline_df = pd.read_csv(file_path, keep_default_na=False, encoding='utf-8')
    
    invalid_airlines = airline_df[airline_df['name'].isna()]
    if not invalid_airlines.empty:
        invalid_airlines.to_csv('invalid_airlines.csv', index=False, encoding='utf-8-sig')
        print(f"有 {len(invalid_airlines)} 条无名称的无效航司，已导出")
    
    airline_df = airline_df.dropna(subset=['name'])
    airline_df['clean_region'] = airline_df['region'].apply(clean_region_name)
    airline_df['region_id'] = airline_df['clean_region'].map(region_name_to_id)
    
    airline_insert = airline_df[['id', 'code', 'name', 'region_id']]
    airline_insert.to_sql('airline', con=engine, if_exists='append', index=False)

    # 4. 导入 Airport 表并输出脏数据
    print("4/6 正在清洗并导入 机场表 (airport)...")
    file_path = DATA_DIR / 'airport.csv'
    airport_df = pd.read_csv(file_path, keep_default_na=False, encoding='utf-8')

    invalid_airports = airport_df[airport_df['iata_code'].isna()]
    if not invalid_airports.empty:
        invalid_airports.to_csv('invalid_airports.csv', index=False, encoding='utf-8-sig')
        print(f"有 {len(invalid_airports)} 条无IATA码的机场，已导出")
        
    airport_df = airport_df.dropna(subset=['iata_code'])
    airport_df['clean_region'] = airport_df['region'].apply(clean_region_name)
    airport_df['region_id'] = airport_df['clean_region'].map(region_name_to_id)
    
    airport_insert = airport_df.drop(columns=['region', 'clean_region'])
    airport_insert.to_sql('airport', con=engine, if_exists='append', index=False)

    # 5. 提前清洗 tickets.csv 脏数据
    print("5/6 正在筛查机票表与未登记的无效航班...")
    file_path = DATA_DIR / 'tickets.csv'
    tickets_df = pd.read_csv(file_path, keep_default_na=False, encoding='utf-8')

    valid_airlines = set(airline_df['name'])
    valid_airports = set(airport_df['iata_code'])

    invalid_tickets_mask = (
        (~tickets_df['airline_name'].isin(valid_airlines)) |
        (~tickets_df['source_code'].isin(valid_airports)) |
        (~tickets_df['destination_code'].isin(valid_airports))
    )
    invalid_tickets = tickets_df[invalid_tickets_mask]
    if not invalid_tickets.empty:
        invalid_tickets.to_csv('invalid_tickets.csv', index=False, encoding='utf-8-sig')
        print(f"有 {len(invalid_tickets)} 条起降机场未知的无效机票数据，已导出")

    tickets_df = tickets_df[~invalid_tickets_mask]

    # 6. 拆分并导入 Flight Route 与 Flight Ticket
    print("6/6 正在处理时间数据并拆分导入...")
    
    # A. 航线表 (Route)
    route_df = tickets_df[['number', 'airline_name', 'source_code', 'destination_code']].drop_duplicates()
    
    with engine.connect() as conn:
        airline_db = pd.read_sql(text('SELECT id as airline_id, name as airline_name FROM airline'), conn)
    route_df = route_df.merge(airline_db, on='airline_name', how='left')
    
    route_insert = route_df[['number', 'airline_id', 'source_code', 'destination_code']].copy()
    route_insert.rename(columns={
        'number': 'flight_number', 
        'source_code': 'source_airport_code', 
        'destination_code': 'destination_airport_code'
    }, inplace=True)
    route_insert.to_sql('flight_route', con=engine, if_exists='append', index=False)

    # B. 机票实例表 (Ticket)
    with engine.connect() as conn:
        route_db = pd.read_sql(text('SELECT route_id, flight_number, source_airport_code, destination_airport_code FROM flight_route'), conn)
    
    ticket_merged = tickets_df.merge(
        route_db, 
        left_on=['number', 'source_code', 'destination_code'], 
        right_on=['flight_number', 'source_airport_code', 'destination_airport_code'], 
        how='inner'
    )
    
    ticket_merged['departure_date'] = pd.to_datetime(ticket_merged['date']).dt.date
    
    # 正则处理包含 "(+1)" 的脏时间数据
    ticket_merged['is_next_day'] = ticket_merged['arrival_time'].astype(str).str.contains(r'\+1')
    ticket_merged['dep_time_clean'] = ticket_merged['departure_time'].astype(str).str.extract(r'(\d{1,2}:\d{2})')[0]
    ticket_merged['arr_time_clean'] = ticket_merged['arrival_time'].astype(str).str.extract(r'(\d{1,2}:\d{2})')[0]
    
    dep_time_obj = pd.to_datetime(ticket_merged['dep_time_clean'], format='%H:%M').dt.time
    arr_time_obj = pd.to_datetime(ticket_merged['arr_time_clean'], format='%H:%M').dt.time
    
    ticket_merged['departure_time_obj'] = dep_time_obj
    ticket_merged['arrival_time_obj'] = arr_time_obj
    
    # 计算跨日
    def calculate_arrival_date(row):
        dep_d = row['departure_date']
        if row['is_next_day'] or row['arrival_time_obj'] < row['departure_time_obj']:
            return dep_d + datetime.timedelta(days=1)
        return dep_d

    ticket_merged['arrival_date'] = ticket_merged.apply(calculate_arrival_date, axis=1)
    ticket_merged['departure_time'] = ticket_merged['departure_time_obj'].apply(lambda x: x.strftime('%H:%M:%S'))
    ticket_merged['arrival_time'] = ticket_merged['arrival_time_obj'].apply(lambda x: x.strftime('%H:%M:%S'))

    ticket_insert = ticket_merged[[
        'route_id', 'departure_date', 'departure_time', 
        'arrival_date', 'arrival_time', 
        'business_price', 'business_remain', 
        'economy_price', 'economy_remain'
    ]]
    ticket_insert.to_sql('flight_ticket', con=engine, if_exists='append', index=False)

    print("\n 数据导入完成")

if __name__ == "__main__":
    main()