
import psycopg2

DB_CONFIG = {
    "host": "localhost",
    "port": 5433,
    "database": "clinic_db",
    "user": "postgres",
    "password": "Nikita12345"
}


def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def test_connection():
    try:
        connection = get_connection()
        print("Подключение к базе успешно!")
        connection.close()
        return True
    except Exception as error:
        print("Ошибка подключения:", error)
        return False
