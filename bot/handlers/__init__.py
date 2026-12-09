from bot.handlers import admin, client

ROUTERS = [admin.router, client.router]  # admin first: its commands must win over catch-all
