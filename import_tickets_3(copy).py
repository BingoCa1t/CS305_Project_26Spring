import csv
import time
import logging
from pathlib import Path
from sqlalchemy import create_engine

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

def main():
    total_start = time.perf_counter()
    csv_file_path = BASE_DIR / 'tickets_data_2000000.csv'
    invalid_csv_path = BASE_DIR / 'invalid_tickets.csv'
    logger.info(f"导入任务开始 | 模式: SQL清洗 + COPY流 | 数据源: {csv_file_path}")

    conn = engine.raw_connection()
    try:
        with conn.cursor() as cur:
            # 1. 动态建立暂存表并加载原始 CSV 数据
            step1_start = time.perf_counter()
            logger.info("步骤 1/3: 正在动态创建临时暂存表并加载原始 CSV 数据...")
            
            with open(csv_file_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.reader(f)
                headers = next(reader)
            
            columns_def = ",\n".join([f'"{h.strip()}" TEXT' for h in headers])
            
            cur.execute(f"""
                CREATE TEMP TABLE staging_tickets (
                    {columns_def}
                );
            """)
            
            with open(csv_file_path, 'r', encoding='utf-8-sig') as f:
                cur.copy_expert("COPY staging_tickets FROM STDIN WITH CSV HEADER", f)
            
            # 获取导入的总行数
            cur.execute("SELECT count(*) FROM staging_tickets;")
            raw_count = cur.fetchone()[0]
            
            logger.info(f"步骤 1/3 完成 | CSV 数据已导入至暂存表 | 耗时: {time.perf_counter() - step1_start:.2f}秒")

            # ==========================================
            # 2. 筛查脏数据并导出
            # ==========================================
            step2_start = time.perf_counter()
            logger.info("步骤 2/3: 正在通过 SQL 校验数据合法性...")
            
            # 查询无效数据的数量
            check_invalid_sql = """
                SELECT count(*) FROM staging_tickets st
                LEFT JOIN airline a ON st.airline_name = a.name
                LEFT JOIN airport src ON st.source_code = src.iata_code
                LEFT JOIN airport dst ON st.destination_code = dst.iata_code
                WHERE a.id IS NULL 
                   OR src.iata_code IS NULL 
                   OR dst.iata_code IS NULL
            """
            cur.execute(check_invalid_sql)
            invalid_count = cur.fetchone()[0]
            
            if invalid_count > 0:
                logger.warning(f"检测到 {invalid_count} 条无效记录，已清洗")
                export_invalid_sql = """
                    COPY (
                        SELECT st.* FROM staging_tickets st
                        LEFT JOIN airline a ON st.airline_name = a.name
                        LEFT JOIN airport src ON st.source_code = src.iata_code
                        LEFT JOIN airport dst ON st.destination_code = dst.iata_code
                        WHERE a.id IS NULL 
                           OR src.iata_code IS NULL 
                           OR dst.iata_code IS NULL
                    ) TO STDOUT WITH CSV HEADER;
                """
                with open(invalid_csv_path, 'w', encoding='utf-8-sig') as f:
                    cur.copy_expert(export_invalid_sql, f)
                    
            clean_count = raw_count - invalid_count
            logger.info(f"步骤 2/3 完成 | 原始行数: {raw_count} | 有效行数: {clean_count} | 耗时: {time.perf_counter() - step2_start:.2f}秒")

            # ==========================================
            # 3. 数据清洗与拆分入库 (纯 SQL 正则匹配与跨日运算)
            # ==========================================
            logger.info("步骤 3/3: 正在执行数据转换 (时间跨日处理) 与拆分入库...")

            # --- A. 抽取并插入唯一航线 (Route) ---
            route_start = time.perf_counter()
            logger.info("正在写入表: flight_route...")
            cur.execute("""
                INSERT INTO flight_route (flight_number, airline_id, source_airport_code, destination_airport_code)
                SELECT DISTINCT
                    st.number,
                    a.id,
                    st.source_code,
                    st.destination_code
                FROM staging_tickets st
                JOIN airline a ON st.airline_name = a.name
                JOIN airport src ON st.source_code = src.iata_code
                JOIN airport dst ON st.destination_code = dst.iata_code
                WHERE NOT EXISTS (
                    SELECT 1 FROM flight_route fr 
                    WHERE fr.flight_number = st.number 
                      AND fr.source_airport_code = st.source_code 
                      AND fr.destination_airport_code = st.destination_code
                );
            """)
            route_count = cur.rowcount
            route_time = time.perf_counter() - route_start
            logger.info(f"表 flight_route 写入完成 | 耗时: {route_time:.2f}秒 | 吞吐量: {route_count/route_time if route_time>0 else 0:.0f} 行/秒")

            # --- B. 跨日计算与实例入库 (Ticket) ---
            ticket_start = time.perf_counter()
            logger.info(f"正在写入表: flight_ticket (待导入记录预计: {clean_count} 条)...")
            cur.execute("""
                INSERT INTO flight_ticket (
                    route_id, departure_date, departure_time, 
                    arrival_date, arrival_time, 
                    business_price, business_remain, 
                    economy_price, economy_remain
                )
                SELECT 
                    fr.route_id,
                    st.date::DATE AS departure_date,
                    (SUBSTRING(st.departure_time FROM '\d{1,2}:\d{2}'))::TIME AS departure_time,
                    CASE 
                        WHEN st.arrival_time LIKE '%+1%' OR 
                             (SUBSTRING(st.arrival_time FROM '\d{1,2}:\d{2}'))::TIME < (SUBSTRING(st.departure_time FROM '\d{1,2}:\d{2}'))::TIME
                        THEN st.date::DATE + INTERVAL '1 day'
                        ELSE st.date::DATE
                    END AS arrival_date,
                    (SUBSTRING(st.arrival_time FROM '\d{1,2}:\d{2}'))::TIME AS arrival_time,
                    NULLIF(st.business_price, '')::NUMERIC AS business_price,
                    NULLIF(st.business_remain, '')::INTEGER AS business_remain,
                    NULLIF(st.economy_price, '')::NUMERIC AS economy_price,
                    NULLIF(st.economy_remain, '')::INTEGER AS economy_remain
                FROM staging_tickets st
                JOIN airline a ON st.airline_name = a.name
                JOIN airport src ON st.source_code = src.iata_code
                JOIN airport dst ON st.destination_code = dst.iata_code
                JOIN flight_route fr ON 
                    fr.flight_number = st.number AND
                    fr.airline_id = a.id AND 
                    fr.source_airport_code = st.source_code AND
                    fr.destination_airport_code = st.destination_code;
            """)
            ticket_count = cur.rowcount
            ticket_time = time.perf_counter() - ticket_start
            logger.info(f"表 flight_ticket 写入完成 | 耗时: {ticket_time:.2f}秒 | 吞吐量: {ticket_count/ticket_time if ticket_time>0 else 0:.0f} 行/秒")

        # 提交事务
        conn.commit()
        
    except Exception as e:
        conn.rollback()
        logger.error(f"导入过程中发生严重错误 {e}")
        raise e
    finally:
        conn.close()

    logger.info(f"导入任务成功结束 | 总计有效记录: {clean_count} | 全局总耗时: {time.perf_counter() - total_start:.2f}秒")

if __name__ == "__main__":
    main()