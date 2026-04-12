import pandas as pd
import numpy as np
import datetime
import time
import logging
from pathlib import Path

# ==========================================
# 0. 配置日志
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# ==========================================
# 1. 配置参数
# ==========================================
NUM_RECORDS = 2000000  # 生成记录数
OUTPUT_FILE = f'tickets_data_{NUM_RECORDS}.csv'

FALSE_RATE = 0.025  # 2.5% 的概率注入脏数据
FALSE_AIRPORTS = ['XXX', 'YYY', 'ZZZ', 'NUL', 'GHO'] 

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'OriginalData'

def load_base_data():
    logger.info("开始加载维度表数据 (airline.csv, airport.csv)...")
    
    airline_df = pd.read_csv(DATA_DIR / 'airline.csv')
    airline_df = airline_df.dropna(subset=['name', 'code'])
    airlines = airline_df['name'].tolist()
    airline_prefixes = airline_df['code'].tolist()
    
    airport_df = pd.read_csv(DATA_DIR / 'airport.csv')
    airport_df = airport_df.dropna(subset=['iata_code'])
    airports = airport_df['iata_code'].tolist()
    
    logger.info("维度表数据加载完成. 航司数量: %d, 机场数量: %d", len(airlines), len(airports))
    return airlines, airline_prefixes, airports

def generate_mock_tickets(num_records):
    logger.info("开始生成模拟数据, 目标记录数: %d, 预设脏数据率: %.2f%%", num_records, FALSE_RATE * 100)
    start_time = time.time()

    airlines_list, prefixes_list, airports_list = load_base_data()
    num_airlines = len(airlines_list)
    num_airports = len(airports_list)

    # ==========================================
    # 1 & 2. 构建核心航线池 (航班号、航司、起点、终点)
    # 保证独立航线的数量约为机票总数的 1/10
    # ==========================================
    target_distinct_routes = max(1, num_records // 10)
    logger.info("正在构建航线池, 目标唯一航线数量 (航班号+起点+终点): %d...", target_distinct_routes)

    # a. 生成航线池中的航司和航班号
    pool_airline_indices = np.random.randint(0, num_airlines, size=target_distinct_routes)
    pool_airline_names = np.array(airlines_list)[pool_airline_indices]
    pool_airline_codes = np.array(prefixes_list)[pool_airline_indices]
    pool_flight_numbers = np.array([
        f"{code}{num:04d}" for code, num in 
        zip(pool_airline_codes, np.random.randint(1000, 9999, size=target_distinct_routes))
    ])

    # b. 生成航线池中的起点和终点
    pool_src_indices = np.random.randint(0, num_airports, size=target_distinct_routes)
    pool_dst_indices = np.random.randint(0, num_airports, size=target_distinct_routes)
    
    # 修正出发地与目的地相同的情况
    same_mask = pool_src_indices == pool_dst_indices
    pool_dst_indices[same_mask] = (pool_dst_indices[same_mask] + 1) % num_airports

    pool_source_codes = np.array(airports_list)[pool_src_indices]
    pool_destination_codes = np.array(airports_list)[pool_dst_indices]

    # c. 将航线池内的组合随机分配给全体数据 (扩充至 num_records)
    logger.info("正在为全体记录分配航线...")
    route_assignment = np.random.randint(0, target_distinct_routes, size=num_records)
    
    airline_names = pool_airline_names[route_assignment]
    flight_numbers = pool_flight_numbers[route_assignment]
    source_codes = pool_source_codes[route_assignment]
    destination_codes = pool_destination_codes[route_assignment]

    # ==========================================
    # 注入“幽灵机场”脏数据
    # ==========================================
    logger.info("正在注入异常测试数据 (幽灵机场)...")
    ghost_src_mask = np.random.rand(num_records) < FALSE_RATE
    ghost_dst_mask = np.random.rand(num_records) < FALSE_RATE
    
    source_codes[ghost_src_mask] = np.random.choice(FALSE_AIRPORTS, size=np.sum(ghost_src_mask))
    destination_codes[ghost_dst_mask] = np.random.choice(FALSE_AIRPORTS, size=np.sum(ghost_dst_mask))

    logger.info("脏数据注入完成. 替换了出发地: %d 条, 目的地: %d 条.", np.sum(ghost_src_mask), np.sum(ghost_dst_mask))

    # 3. 随机生成日期
    logger.info("生成日期与时间数据...")
    base_date = datetime.date(2026, 5, 1)
    days_offset = np.random.randint(0, 30, size=num_records)
    dates = [ (base_date + datetime.timedelta(days=int(d))).strftime('%Y-%m-%d') for d in days_offset ]

    # 4. 随机生成起飞时间和模拟跨日时长
    dep_hours = np.random.randint(0, 24, size=num_records)
    dep_mins = np.random.randint(0, 60, size=num_records)
    duration_hours = np.random.randint(1, 15, size=num_records)
    duration_mins = np.random.randint(0, 60, size=num_records)

    arr_hours = dep_hours + duration_hours
    arr_mins = dep_mins + duration_mins
    min_carry = arr_mins // 60
    arr_mins = arr_mins % 60
    arr_hours = arr_hours + min_carry
    is_next_day = arr_hours >= 24
    arr_hours = arr_hours % 24

    departure_times = [f"{h:02d}:{m:02d}" for h, m in zip(dep_hours, dep_mins)]
    arrival_times = [
        f"{h:02d}:{m:02d} (+1)" if nxt else f"{h:02d}:{m:02d}"
        for h, m, nxt in zip(arr_hours, arr_mins, is_next_day)
    ]

    # 5. 随机生成价格和余票
    logger.info("生成票价与库存数据...")
    business_prices = np.random.uniform(2000, 15000, size=num_records).round(2)
    economy_prices = np.random.uniform(500, 4000, size=num_records).round(2)
    business_remains = np.random.randint(0, 30, size=num_records)
    economy_remains = np.random.randint(0, 250, size=num_records)

    # 6. 组装 DataFrame
    logger.info("正在组装最终的 DataFrame...")
    df = pd.DataFrame({
        'number': flight_numbers,
        'date': dates,
        'departure_time': departure_times,
        'arrival_time': arrival_times,
        'source_code': source_codes,
        'destination_code': destination_codes,
        'airline_name': airline_names,
        'business_price': business_prices,
        'business_remain': business_remains,
        'economy_price': economy_prices,
        'economy_remain': economy_remains
    })

    elapsed_time = time.time() - start_time
    logger.info("模拟数据生成完毕, 总计耗时: %.2f 秒.", elapsed_time)
    return df

if __name__ == '__main__':
    if not DATA_DIR.exists():
        logger.error("找不到数据文件夹: %s. 请检查路径设置.", DATA_DIR)
    else:
        tickets_df = generate_mock_tickets(NUM_RECORDS)
        out_path = BASE_DIR / OUTPUT_FILE
        
        logger.info("正在写入 CSV 文件...")
        tickets_df.to_csv(out_path, index=False, encoding='utf-8')
        logger.info("文件导出成功, 路径: %s", out_path)