Rent A Car – Backend Management System
Rent A Car is a robust backend solution designed to streamline car rental operations. It features a comprehensive booking system, fleet management, and automated status tracking. The system is built with scalability and clean architecture in mind, making it suitable for both small businesses and larger rental agencies.

🚀 Technology Stack
Backend: Python 3.x, Django, Django Rest Framework (DRF)

Database: PostgreSQL (Production), SQLite (Development)

Task Queue: Celery & Redis (for automated email notifications and booking expirations)

Containerization: Docker & Docker Compose

Documentation: Swagger / ReDoc (OpenAPI)

✨ Key Features
User Authentication: Secure JWT-based authentication for Customers and Administrators.

Fleet Management: CRUD operations for vehicles, including brand, model, daily rates, and real-time availability status.

Advanced Booking Logic: Prevents double-booking and calculates total rental costs based on duration.

Search & Filtering: Dynamic filtering by car category (SUV, Sedan, Luxury), price range, and location.

Telegram Integration: Automated notifications for admins when a new booking is created.