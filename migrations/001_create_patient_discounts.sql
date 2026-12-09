
-- Добавляем категорию пациентам
ALTER TABLE patients
ADD COLUMN IF NOT EXISTS category VARCHAR(30)
NOT NULL DEFAULT 'Обычный';

-- Создаём таблицу скидок
CREATE TABLE IF NOT EXISTS patient_discounts (
    id SERIAL PRIMARY KEY,
    category VARCHAR(30) NOT NULL UNIQUE,
    discount_percent NUMERIC(5,2) NOT NULL
);

-- Добавляем начальные категории и скидки
INSERT INTO patient_discounts (category, discount_percent)
VALUES
    ('Обычный', 0),
    ('Студент', 10),
    ('Ребёнок', 15),
    ('Пенсионер', 15),
    ('Инвалидность', 20)
ON CONFLICT (category) DO NOTHING;
