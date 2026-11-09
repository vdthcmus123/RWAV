# Lệnh tắt cho môi trường có make (Git Bash / WSL / Linux / macOS).
# Trên PowerShell thuần, chạy trực tiếp các lệnh docker compose tương ứng (xem README).

.PHONY: up down reset ps logs topics psql smoke test lint

up:
	docker compose up -d

down:
	docker compose down

reset:            ## XÓA dữ liệu Kafka + DB rồi khởi tạo lại
	docker compose down -v
	docker compose up -d

ps:
	docker compose ps

logs:
	docker compose logs -f --tail=100

topics:
	docker compose run --rm kafka-init

psql:
	docker compose exec timescaledb psql -U rwav -d rwav

smoke:
	python scripts/smoke_test.py

test:
	pytest tests/unit

lint:
	ruff check libs scripts tests
