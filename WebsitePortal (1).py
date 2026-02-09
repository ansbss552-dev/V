import discord
from discord.ext import commands
import asyncio
import sqlite3
import uuid
import json
import secrets
import os
from datetime import datetime
from urllib.parse import urlencode
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
import uvicorn
import aiohttp

class PortalCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        
        with open('configweb.json', 'r') as f:
            self.config = json.load(f)
        
        self.db_path = "portal.db"
        self.conn = None
        self.cursor = None
        self.init_db()
        
        self.app = FastAPI(title="ONYLN Portal")
        self.setup_routes()
        self.server_task = None

    def init_db(self):
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.cursor = self.conn.cursor()
        
        tables = [
            """CREATE TABLE IF NOT EXISTS users (
                discord_id TEXT PRIMARY KEY,
                username TEXT,
                avatar_url TEXT,
                access_token TEXT,
                refresh_token TEXT,
                expires_at REAL,
                created_at TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS appeals (
                id TEXT PRIMARY KEY,
                discord_id TEXT,
                username TEXT,
                type TEXT,
                answers TEXT,
                status TEXT DEFAULT 'pending',
                discord_message_id TEXT,
                reviewed_by TEXT,
                review_reason TEXT,
                created_at TIMESTAMP,
                reviewed_at TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                discord_id TEXT,
                username TEXT,
                type TEXT,
                target TEXT,
                answers TEXT,
                status TEXT DEFAULT 'pending',
                discord_message_id TEXT,
                reviewed_by TEXT,
                review_reason TEXT,
                created_at TIMESTAMP,
                reviewed_at TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS applications (
                id TEXT PRIMARY KEY,
                discord_id TEXT,
                username TEXT,
                type TEXT,
                answers TEXT,
                status TEXT DEFAULT 'pending',
                discord_message_id TEXT,
                reviewed_by TEXT,
                review_reason TEXT,
                created_at TIMESTAMP,
                reviewed_at TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS user_sessions (
                session_id TEXT PRIMARY KEY,
                discord_id TEXT,
                created_at TIMESTAMP
            )"""
        ]
        
        for table in tables:
            self.cursor.execute(table)
        self.conn.commit()

    def get_user(self, discord_id):
        self.cursor.execute('SELECT * FROM users WHERE discord_id = ?', (discord_id,))
        row = self.cursor.fetchone()
        if row:
            return {
                'discord_id': row[0],
                'username': row[1],
                'avatar_url': row[2],
                'access_token': row[3],
                'refresh_token': row[4],
                'expires_at': row[5],
                'created_at': row[6]
            }
        return None

    def create_user(self, discord_id, username, avatar_url, access_token, refresh_token, expires_at):
        self.cursor.execute('INSERT OR REPLACE INTO users VALUES (?, ?, ?, ?, ?, ?, ?)',
                          (discord_id, username, avatar_url, access_token, refresh_token, expires_at, datetime.now()))
        self.conn.commit()

    def create_appeal(self, discord_id, username, appeal_type, answers):
        appeal_id = f"A{str(uuid.uuid4())[:7].upper()}"
        self.cursor.execute('INSERT INTO appeals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                          (appeal_id, discord_id, username, appeal_type, json.dumps(answers), 
                           'pending', None, None, None, datetime.now(), None))
        self.conn.commit()
        return appeal_id

    def create_report(self, discord_id, username, report_type, target, answers):
        report_id = f"R{str(uuid.uuid4())[:7].upper()}"
        self.cursor.execute('INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                          (report_id, discord_id, username, report_type, target, json.dumps(answers), 
                           'pending', None, None, None, datetime.now(), None))
        self.conn.commit()
        return report_id

    def create_application(self, discord_id, username, app_type, answers):
        app_id = f"AP{str(uuid.uuid4())[:7].upper()}"
        self.cursor.execute('INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                          (app_id, discord_id, username, app_type, json.dumps(answers), 
                           'pending', None, None, None, datetime.now(), None))
        self.conn.commit()
        return app_id

    def update_appeal_status(self, appeal_id, status, reviewer_id, reason):
        self.cursor.execute('UPDATE appeals SET status = ?, reviewed_by = ?, review_reason = ?, reviewed_at = ? WHERE id = ?',
                          (status, reviewer_id, reason, datetime.now(), appeal_id))
        self.conn.commit()

    def update_report_status(self, report_id, status, reviewer_id, reason):
        self.cursor.execute('UPDATE reports SET status = ?, reviewed_by = ?, review_reason = ?, reviewed_at = ? WHERE id = ?',
                          (status, reviewer_id, reason, datetime.now(), report_id))
        self.conn.commit()

    def update_application_status(self, app_id, status, reviewer_id, reason):
        self.cursor.execute('UPDATE applications SET status = ?, reviewed_by = ?, review_reason = ?, reviewed_at = ? WHERE id = ?',
                          (status, reviewer_id, reason, datetime.now(), app_id))
        self.conn.commit()

    def get_user_requests(self, discord_id):
        requests = []
        
        self.cursor.execute('SELECT id, type, status, created_at FROM appeals WHERE discord_id = ? ORDER BY created_at DESC', (discord_id,))
        for row in self.cursor.fetchall():
            requests.append({
                'id': row[0],
                'type': 'Appeal',
                'subtype': row[1],
                'title': f"{row[1].title()} Appeal",
                'status': row[2],
                'created_at': row[3]
            })
        
        self.cursor.execute('SELECT id, type, status, created_at FROM reports WHERE discord_id = ? ORDER BY created_at DESC', (discord_id,))
        for row in self.cursor.fetchall():
            requests.append({
                'id': row[0],
                'type': 'Report',
                'subtype': row[1],
                'title': f"{row[1].title()} Report",
                'status': row[2],
                'created_at': row[3]
            })
        
        self.cursor.execute('SELECT id, type, status, created_at FROM applications WHERE discord_id = ? ORDER BY created_at DESC', (discord_id,))
        for row in self.cursor.fetchall():
            requests.append({
                'id': row[0],
                'type': 'Application',
                'subtype': row[1],
                'title': f"{row[1].title()} Application",
                'status': row[2],
                'created_at': row[3]
            })
        
        requests.sort(key=lambda x: x['created_at'], reverse=True)
        return requests

    def get_session(self, request: Request):
        session_id = request.cookies.get('session_id')
        if session_id:
            self.cursor.execute('SELECT discord_id FROM user_sessions WHERE session_id = ?', (session_id,))
            row = self.cursor.fetchone()
            if row:
                discord_id = row[0]
                self.cursor.execute('SELECT * FROM users WHERE discord_id = ?', (discord_id,))
                user_row = self.cursor.fetchone()
                if user_row:
                    return {
                        'id': user_row[0],
                        'username': user_row[1],
                        'avatar': user_row[2]
                    }
        return None

    def create_session(self, user_data):
        session_id = secrets.token_urlsafe(32)
        self.cursor.execute('INSERT OR REPLACE INTO user_sessions VALUES (?, ?, ?)',
                          (session_id, user_data['id'], datetime.now()))
        self.conn.commit()
        return session_id

    def delete_session(self, session_id):
        self.cursor.execute('DELETE FROM user_sessions WHERE session_id = ?', (session_id,))
        self.conn.commit()

    async def check_server_status(self):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f'https://api.mcstatus.io/v2/status/bedrock/{self.config["server_ip"]}:{self.config["server_port"]}', timeout=5) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return data.get('online', False)
        except:
            return False

    async def send_to_discord(self, request_type, request_id, data):
        try:
            channel_key = f"{request_type}_channel"
            channel_id = self.config['discord_channels'].get(channel_key)
            
            if not channel_id:
                print(f"No channel set for {request_type}")
                return
            
            channel = self.bot.get_channel(int(channel_id))
            if not channel:
                print(f"Channel not found: {channel_id}")
                return
            
            if request_type == 'appeal':
                color = discord.Color.blue()
                embed = discord.Embed(
                    title=f"⚖️ Appeal #{request_id}",
                    description=f"**Type:** {data['type']}\n**User:** {data['username']}",
                    color=color,
                    timestamp=datetime.now()
                )
                
                for i, answer in enumerate(data['answers'], 1):
                    if answer.strip():
                        embed.add_field(
                            name=f"Question {i}",
                            value=answer[:1024],
                            inline=False
                        )
                
            elif request_type == 'report':
                color = discord.Color.red()
                embed = discord.Embed(
                    title=f"⚠️ Report #{request_id}",
                    description=f"**Type:** {data['type']}\n**User:** {data['username']}\n**Target:** {data['target']}",
                    color=color,
                    timestamp=datetime.now()
                )
                
                for i, answer in enumerate(data['answers'], 1):
                    if answer.strip():
                        embed.add_field(
                            name=f"Answer {i}",
                            value=answer[:1024],
                            inline=False
                        )
                
            elif request_type == 'application':
                color = discord.Color.green()
                embed = discord.Embed(
                    title=f"👨‍💼 Application #{request_id}",
                    description=f"**Position:** {data['type']}\n**User:** {data['username']}",
                    color=color,
                    timestamp=datetime.now()
                )
                
                for i, answer in enumerate(data['answers'], 1):
                    if answer.strip():
                        embed.add_field(
                            name=f"Question {i}",
                            value=answer[:1024],
                            inline=False
                        )
            
            embed.set_footer(text=f"ID: {request_id} • Status: Pending")
            
            view = discord.ui.View()
            
            async def approve_callback(interaction: discord.Interaction):
                await interaction.response.defer()
                if request_type == 'appeal':
                    self.update_appeal_status(request_id, 'approved', str(interaction.user.id), f"Approved by {interaction.user.name}")
                elif request_type == 'report':
                    self.update_report_status(request_id, 'approved', str(interaction.user.id), f"Approved by {interaction.user.name}")
                elif request_type == 'application':
                    self.update_application_status(request_id, 'approved', str(interaction.user.id), f"Approved by {interaction.user.name}")
                
                embed.color = discord.Color.green()
                embed.set_footer(text=f"✅ Approved by {interaction.user.name}")
                await interaction.message.edit(embed=embed, view=None)
                await interaction.followup.send(f"✅ {request_type.title()} #{request_id} has been approved.", ephemeral=True)
            
            async def deny_callback(interaction: discord.Interaction):
                await interaction.response.defer()
                if request_type == 'appeal':
                    self.update_appeal_status(request_id, 'denied', str(interaction.user.id), f"Denied by {interaction.user.name}")
                elif request_type == 'report':
                    self.update_report_status(request_id, 'denied', str(interaction.user.id), f"Denied by {interaction.user.name}")
                elif request_type == 'application':
                    self.update_application_status(request_id, 'denied', str(interaction.user.id), f"Denied by {interaction.user.name}")
                
                embed.color = discord.Color.red()
                embed.set_footer(text=f"❌ Denied by {interaction.user.name}")
                await interaction.message.edit(embed=embed, view=None)
                await interaction.followup.send(f"❌ {request_type.title()} #{request_id} has been denied.", ephemeral=True)
            
            approve_btn = discord.ui.Button(label="Approve", style=discord.ButtonStyle.success, custom_id=f"approve_{request_type}_{request_id}")
            deny_btn = discord.ui.Button(label="Deny", style=discord.ButtonStyle.danger, custom_id=f"deny_{request_type}_{request_id}")
            
            approve_btn.callback = approve_callback
            deny_btn.callback = deny_callback
            
            view.add_item(approve_btn)
            view.add_item(deny_btn)
            
            message = await channel.send(embed=embed, view=view)
            
            if request_type == 'appeal':
                self.cursor.execute('UPDATE appeals SET discord_message_id = ? WHERE id = ?', (str(message.id), request_id))
            elif request_type == 'report':
                self.cursor.execute('UPDATE reports SET discord_message_id = ? WHERE id = ?', (str(message.id), request_id))
            elif request_type == 'application':
                self.cursor.execute('UPDATE applications SET discord_message_id = ? WHERE id = ?', (str(message.id), request_id))
            
            self.conn.commit()
            
        except Exception as e:
            print(f"Send to Discord error: {e}")

    def get_base_html(self, content, user=None):
        bot_avatar = self.bot.user.avatar.url if self.bot.user.avatar else "https://cdn.discordapp.com/embed/avatars/0.png"
        
        css = '''
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
            font-family: 'Orbitron', 'Segoe UI', sans-serif;
        }
        
        body {
            background-color: #0a0a0a;
            color: #ffffff;
            min-height: 100vh;
            overflow-x: hidden;
        }
        
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 20px 25px;
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            z-index: 1000;
            background: rgba(10, 10, 10, 0.9);
            backdrop-filter: blur(10px);
        }
        
        .menu-icon {
            cursor: pointer;
            z-index: 1001;
        }
        
        .menu-icon span {
            display: block;
            width: 28px;
            height: 2px;
            background: #ff4d4d;
            margin: 6px 0;
            border-radius: 2px;
            transition: 0.3s;
        }
        
        .login-btn {
            background-color: #d32f2f;
            color: white;
            border: none;
            padding: 10px 22px;
            font-weight: 800;
            border-radius: 6px;
            cursor: pointer;
            display: flex;
            align-items: center;
            gap: 8px;
            transition: 0.3s;
            z-index: 1000;
        }
        
        .login-btn:hover {
            background-color: #ff3b3b;
            box-shadow: 0 0 15px rgba(255, 0, 0, 0.4);
        }
        
        .main-content {
            padding-top: 80px;
            height: 100vh;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
        }
        
        .logo-container {
            position: relative;
            width: 130px;
            height: 130px;
            border-radius: 50%;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            margin-bottom: 25px;
            overflow: hidden;
            border: 2.5px solid #ff3b3b;
            animation: pulse-red 2s infinite ease-in-out;
        }
        
        .logo-container img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            border-radius: 50%;
        }
        
        .brand-text {
            font-size: 5rem;
            font-weight: 900;
            color: #ff4d4d;
            margin: 0;
            text-transform: uppercase;
            letter-spacing: -2px;
            animation: text-glow 2s infinite ease-in-out;
            font-family: 'Orbitron', monospace;
        }
        
        .status-badge {
            background: rgba(40, 10, 10, 0.6);
            border: 1px solid #5a1a1a;
            padding: 10px 30px;
            border-radius: 30px;
            color: #ff4d4d;
            font-size: 0.95rem;
            margin: 40px 0;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        
        .status-dot {
            height: 10px;
            width: 10px;
            background-color: #ff0000;
            border-radius: 50%;
            box-shadow: 0 0 10px #ff0000;
        }
        
        .connection-details {
            display: flex;
            flex-direction: column;
            gap: 10px;
        }
        
        .info-row {
            font-size: 2.2rem;
            font-weight: 800;
            color: #ff4d4d;
        }
        
        .label {
            color: #ff4d4d;
            margin-right: 15px;
            text-transform: uppercase;
            font-size: 1.8rem;
        }
        
        .sidebar {
            position: fixed;
            top: 0;
            left: -300px;
            width: 300px;
            height: 100vh;
            background: rgba(10, 10, 10, 0.98);
            backdrop-filter: blur(10px);
            border-right: 2px solid #ff4d4d;
            transition: left 0.3s ease;
            z-index: 999;
            padding: 80px 20px 20px;
            display: flex;
            flex-direction: column;
            gap: 15px;
            overflow-y: auto;
        }
        
        .sidebar.active {
            left: 0;
        }
        
        .sidebar-item {
            padding: 15px 20px;
            color: #ffffff;
            text-decoration: none;
            border-radius: 8px;
            transition: 0.3s;
            display: flex;
            align-items: center;
            gap: 15px;
            font-weight: 600;
            font-size: 16px;
            border: 1px solid rgba(255, 77, 77, 0.2);
            background: rgba(255, 77, 77, 0.05);
        }
        
        .sidebar-item:hover {
            background: rgba(255, 77, 77, 0.15);
            border-color: #ff4d4d;
            transform: translateX(5px);
        }
        
        .sidebar-item i {
            width: 20px;
            text-align: center;
            color: #ff4d4d;
        }
        
        .overlay {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(0, 0, 0, 0.8);
            backdrop-filter: blur(5px);
            z-index: 998;
            display: none;
        }
        
        .overlay.active {
            display: block;
        }
        
        .dashboard-embed {
            position: fixed;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            background: #1a1a1a;
            border: 2px solid #ff4d4d;
            border-radius: 15px;
            width: 90%;
            max-width: 800px;
            max-height: 80vh;
            overflow-y: auto;
            z-index: 1002;
            display: none;
            padding: 30px;
        }
        
        .dashboard-embed.active {
            display: block;
            animation: slideUp 0.3s ease;
        }
        
        .dashboard-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 25px;
            padding-bottom: 15px;
            border-bottom: 1px solid rgba(255, 77, 77, 0.3);
        }
        
        .dashboard-title {
            font-size: 24px;
            font-weight: 700;
            color: #ff4d4d;
        }
        
        .close-btn {
            background: none;
            border: none;
            color: #ff4d4d;
            font-size: 24px;
            cursor: pointer;
            padding: 5px 10px;
            border-radius: 5px;
            transition: 0.3s;
        }
        
        .close-btn:hover {
            background: rgba(255, 77, 77, 0.1);
        }
        
        .dashboard-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        
        .dashboard-card {
            background: rgba(26, 26, 38, 0.8);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 10px;
            padding: 25px;
            cursor: pointer;
            transition: all 0.3s ease;
            text-align: center;
        }
        
        .dashboard-card:hover {
            transform: translateY(-5px);
            border-color: #ff4d4d;
            box-shadow: 0 10px 25px rgba(255, 77, 77, 0.2);
        }
        
        .card-icon {
            font-size: 36px;
            color: #ff4d4d;
            margin-bottom: 15px;
        }
        
        .card-title {
            font-size: 18px;
            font-weight: 600;
            margin-bottom: 10px;
            color: #ffffff;
        }
        
        .card-desc {
            color: #aaaaaa;
            font-size: 14px;
            line-height: 1.5;
        }
        
        .requests-embed {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: #0a0a0a;
            z-index: 1001;
            display: none;
            overflow-y: auto;
            padding: 80px 20px 20px;
        }
        
        .requests-embed.active {
            display: block;
        }
        
        .requests-header {
            text-align: center;
            margin-bottom: 30px;
        }
        
        .requests-title {
            font-size: 32px;
            font-weight: 700;
            color: #ff4d4d;
            margin-bottom: 10px;
        }
        
        .requests-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
            gap: 20px;
            max-width: 1200px;
            margin: 0 auto;
        }
        
        .request-card {
            background: rgba(26, 26, 38, 0.8);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 12px;
            padding: 25px;
            transition: all 0.3s ease;
            cursor: pointer;
        }
        
        .request-card:hover {
            border-color: #ff4d4d;
            box-shadow: 0 10px 25px rgba(255, 77, 77, 0.2);
            transform: translateY(-3px);
        }
        
        .request-id {
            font-size: 12px;
            color: #ff4d4d;
            margin-bottom: 10px;
            font-weight: 600;
        }
        
        .request-type {
            font-size: 14px;
            color: #888888;
            margin-bottom: 5px;
        }
        
        .request-title {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 15px;
            color: #ffffff;
        }
        
        .request-meta {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-top: 20px;
            padding-top: 15px;
            border-top: 1px solid rgba(255, 255, 255, 0.1);
        }
        
        .request-date {
            font-size: 14px;
            color: #666666;
        }
        
        .request-status {
            padding: 6px 15px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
        }
        
        .status-open {
            background: rgba(255, 204, 0, 0.1);
            color: #ffcc00;
            border: 1px solid rgba(255, 204, 0, 0.3);
        }
        
        .status-pending {
            background: rgba(255, 204, 0, 0.1);
            color: #ffcc00;
            border: 1px solid rgba(255, 204, 0, 0.3);
        }
        
        .status-approved {
            background: rgba(0, 255, 136, 0.1);
            color: #00ff88;
            border: 1px solid rgba(0, 255, 136, 0.3);
        }
        
        .status-denied {
            background: rgba(255, 68, 68, 0.1);
            color: #ff4444;
            border: 1px solid rgba(255, 68, 68, 0.3);
        }
        
        .status-closed {
            background: rgba(255, 68, 68, 0.1);
            color: #ff4444;
            border: 1px solid rgba(255, 68, 68, 0.3);
        }
        
        .form-embed {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: #0a0a0a;
            z-index: 1003;
            display: none;
            overflow-y: auto;
            padding: 80px 20px 20px;
        }
        
        .form-embed.active {
            display: block;
        }
        
        .form-container {
            max-width: 600px;
            margin: 0 auto;
            background: #1a1a1a;
            border: 2px solid #ff4d4d;
            border-radius: 15px;
            padding: 30px;
        }
        
        .form-header {
            margin-bottom: 30px;
            text-align: center;
        }
        
        .form-title {
            font-size: 28px;
            font-weight: 700;
            color: #ff4d4d;
            margin-bottom: 10px;
        }
        
        .form-subtitle {
            color: #888888;
            font-size: 16px;
        }
        
        .form-group {
            margin-bottom: 25px;
        }
        
        .form-label {
            display: block;
            margin-bottom: 10px;
            color: #ffffff;
            font-weight: 600;
            font-size: 16px;
        }
        
        .form-input {
            width: 100%;
            padding: 15px;
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 8px;
            color: #ffffff;
            font-size: 16px;
            transition: 0.3s;
        }
        
        .form-input:focus {
            outline: none;
            border-color: #ff4d4d;
            box-shadow: 0 0 0 3px rgba(255, 77, 77, 0.1);
        }
        
        .form-textarea {
            width: 100%;
            min-height: 120px;
            padding: 15px;
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 8px;
            color: #ffffff;
            font-size: 16px;
            resize: vertical;
            font-family: inherit;
            transition: 0.3s;
        }
        
        .form-textarea:focus {
            outline: none;
            border-color: #ff4d4d;
            box-shadow: 0 0 0 3px rgba(255, 77, 77, 0.1);
        }
        
        .form-select {
            width: 100%;
            padding: 15px;
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 8px;
            color: #ffffff;
            font-size: 16px;
            cursor: pointer;
            transition: 0.3s;
        }
        
        .form-select:focus {
            outline: none;
            border-color: #ff4d4d;
            box-shadow: 0 0 0 3px rgba(255, 77, 77, 0.1);
        }
        
        .form-submit {
            width: 100%;
            padding: 18px;
            background: linear-gradient(45deg, #ff4d4d, #d32f2f);
            color: white;
            border: none;
            border-radius: 8px;
            font-size: 18px;
            font-weight: 700;
            cursor: pointer;
            transition: 0.3s;
            margin-top: 10px;
        }
        
        .form-submit:hover {
            background: linear-gradient(45deg, #ff6666, #ff4d4d);
            transform: translateY(-2px);
            box-shadow: 0 10px 25px rgba(255, 77, 77, 0.3);
        }
        
        .back-btn {
            position: absolute;
            top: 20px;
            left: 20px;
            background: rgba(255, 77, 77, 0.1);
            border: 1px solid #ff4d4d;
            color: #ff4d4d;
            padding: 10px 20px;
            border-radius: 6px;
            cursor: pointer;
            font-weight: 600;
            transition: 0.3s;
            z-index: 1004;
        }
        
        .back-btn:hover {
            background: rgba(255, 77, 77, 0.2);
        }
        
        .category-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        
        .category-card {
            background: rgba(26, 26, 38, 0.8);
            border: 1px solid rgba(255, 77, 77, 0.3);
            border-radius: 12px;
            padding: 25px;
            cursor: pointer;
            transition: all 0.3s ease;
            text-align: center;
        }
        
        .category-card:hover {
            transform: translateY(-5px);
            border-color: #ff4d4d;
            box-shadow: 0 10px 25px rgba(255, 77, 77, 0.2);
        }
        
        .category-icon {
            font-size: 36px;
            color: #ff4d4d;
            margin-bottom: 15px;
        }
        
        .category-title {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 10px;
            color: #ffffff;
        }
        
        .category-desc {
            color: #aaaaaa;
            font-size: 14px;
            line-height: 1.5;
        }
        
        .action-buttons {
            display: flex;
            gap: 10px;
            margin-top: 10px;
        }
        
        .action-btn {
            flex: 1;
            padding: 12px;
            border: none;
            border-radius: 8px;
            font-weight: 600;
            cursor: pointer;
            transition: 0.3s;
            font-size: 14px;
        }
        
        .approve-btn {
            background: linear-gradient(45deg, #00ff88, #00dbde);
            color: white;
        }
        
        .deny-btn {
            background: linear-gradient(45deg, #ff4444, #d32f2f);
            color: white;
        }
        
        .close-btn-small {
            background: linear-gradient(45deg, #ff9900, #ff6600);
            color: white;
        }
        
        .action-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 15px rgba(0, 0, 0, 0.3);
        }
        
        .notification {
            position: fixed;
            top: 20px;
            right: 20px;
            background: rgba(26, 26, 38, 0.95);
            border: 2px solid #ff4d4d;
            border-radius: 10px;
            padding: 20px;
            z-index: 2000;
            display: none;
            max-width: 400px;
            animation: slideInRight 0.3s ease;
        }
        
        .notification.show {
            display: block;
        }
        
        @keyframes pulse-red {
            0% { box-shadow: 0 0 10px #ff0000; border-color: #ff0000; }
            50% { box-shadow: 0 0 30px #ff0000, inset 0 0 15px rgba(255,0,0,0.3); border-color: #ff4d4d; }
            100% { box-shadow: 0 0 10px #ff0000; border-color: #ff0000; }
        }
        
        @keyframes text-glow {
            0% { text-shadow: 0 0 10px rgba(255,0,0,0.2); }
            50% { text-shadow: 0 0 25px rgba(255,0,0,0.8); }
            100% { text-shadow: 0 0 10px rgba(255,0,0,0.2); }
        }
        
        @keyframes slideUp {
            from { transform: translate(-50%, -40%); opacity: 0; }
            to { transform: translate(-50%, -50%); opacity: 1; }
        }
        
        @keyframes slideInRight {
            from { transform: translateX(100%); opacity: 0; }
            to { transform: translateX(0); opacity: 1; }
        }
        
        @media (max-width: 768px) {
            .brand-text {
                font-size: 3rem;
            }
            
            .info-row {
                font-size: 1.8rem;
            }
            
            .label {
                font-size: 1.4rem;
            }
            
            .requests-grid {
                grid-template-columns: 1fr;
            }
            
            .dashboard-grid {
                grid-template-columns: 1fr;
            }
            
            .category-grid {
                grid-template-columns: 1fr;
            }
        }
        '''
        
        ticket_url = self.config.get('ticket_system_url', '#')
        
        html = f'''
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>Onyln Portal</title>
            <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Orbitron:wght@400;700;900&display=swap">
            <style>{css}</style>
        </head>
        <body>
            <header>
                <div class="menu-icon" onclick="toggleSidebar()">
                    <span></span>
                    <span></span>
                    <span></span>
                </div>
                {f'''
                <div style="display: flex; align-items: center; gap: 15px;">
                    <img src="{user['avatar'] or bot_avatar}" 
                         style="width: 40px; height: 40px; border-radius: 50%; border: 2px solid #ff4d4d;">
                    <span style="font-weight: 600; color: #ff4d4d;">{user['username'].split('#')[0]}</span>
                    <button class="login-btn" onclick="logout()">LOGOUT</button>
                </div>
                ''' if user else '''
                <button class="login-btn" onclick="window.location.href='/login'">➜ LOGIN</button>
                '''}
            </header>
            
            <div class="sidebar">
                <a href="/home" class="sidebar-item">
                    <i class="fas fa-home"></i> Home
                </a>
                <a href="/dashboard" class="sidebar-item">
                    <i class="fas fa-tachometer-alt"></i> Dashboard
                </a>
                <a href="/myrequests" class="sidebar-item">
                    <i class="fas fa-list"></i> My Requests
                </a>
                <a href="{self.config['store_url']}" target="_blank" class="sidebar-item">
                    <i class="fas fa-store"></i> Store
                </a>
                <a href="{self.config['discord_invite']}" target="_blank" class="sidebar-item">
                    <i class="fab fa-discord"></i> Discord
                </a>
            </div>
            
            <div class="overlay" id="overlay" onclick="closeAll()"></div>
            
            <div class="dashboard-embed" id="dashboardEmbed">
                <div class="dashboard-header">
                    <h2 class="dashboard-title">Dashboard</h2>
                    <button class="close-btn" onclick="closeDashboard()">×</button>
                </div>
                
                <div class="dashboard-grid">
                    <a href="{ticket_url}" target="_blank" style="text-decoration: none; color: inherit;" onclick="event.stopPropagation();">
                        <div class="dashboard-card">
                            <div class="card-icon">🎫</div>
                            <div class="card-title">Ticket</div>
                            <div class="card-desc">Need help or report an issue</div>
                        </div>
                    </a>
                    
                    <div class="dashboard-card" onclick="window.location.href='/dashboard/appeal'">
                        <div class="card-icon">⚖️</div>
                        <div class="card-title">Appeal</div>
                        <div class="card-desc">Appeal a ban, mute, or warning</div>
                    </div>
                    
                    <div class="dashboard-card" onclick="window.location.href='/dashboard/report'">
                        <div class="card-icon">⚠️</div>
                        <div class="card-title">Report</div>
                        <div class="card-desc">Report a player or staff member</div>
                    </div>
                    
                    <div class="dashboard-card" onclick="window.location.href='/dashboard/application'">
                        <div class="card-icon">👨‍💼</div>
                        <div class="card-title">Apply for Staff</div>
                        <div class="card-desc">Join our team</div>
                    </div>
                </div>
            </div>
            
            <div class="requests-embed" id="requestsEmbed">
                <button class="back-btn" onclick="window.location.href='/home'">← Back</button>
                <div class="requests-header">
                    <h2 class="requests-title">My Requests</h2>
                    <p style="color: #888888;">All your pending requests</p>
                </div>
                <div class="requests-grid" id="requestsGrid">
                </div>
            </div>
            
            <div class="form-embed" id="formEmbed">
                <button class="back-btn" onclick="goBackFromForm()">← Back</button>
                <div class="form-container" id="formContainer">
                </div>
            </div>
            
            <div class="notification" id="notification">
                <div id="notificationContent"></div>
            </div>
            
            <div class="main-content" id="mainContent">
                {content}
            </div>
            
            <script src="https://kit.fontawesome.com/a076d05399.js" crossorigin="anonymous"></script>
            <script>
                let currentFormType = '';
                let currentCategory = '';
                
                function toggleSidebar() {{
                    const sidebar = document.querySelector('.sidebar');
                    const overlay = document.getElementById('overlay');
                    sidebar.classList.toggle('active');
                    overlay.classList.toggle('active');
                }}
                
                function closeAll() {{
                    document.querySelector('.sidebar').classList.remove('active');
                    document.getElementById('overlay').classList.remove('active');
                    document.getElementById('dashboardEmbed').classList.remove('active');
                    document.getElementById('requestsEmbed').classList.remove('active');
                    document.getElementById('formEmbed').classList.remove('active');
                }}
                
                function showHome() {{
                    window.location.href = '/home';
                }}
                
                function showDashboard() {{
                    window.location.href = '/dashboard';
                }}
                
                function closeDashboard() {{
                    document.getElementById('dashboardEmbed').classList.remove('active');
                    document.getElementById('overlay').classList.remove('active');
                }}
                
                async function loadMyRequests() {{
                    try {{
                        const response = await fetch('/api/my-requests');
                        if (response.status === 401) {{
                            window.location.href = '/login';
                            return;
                        }}
                        const data = await response.json();
                        
                        const grid = document.getElementById('requestsGrid');
                        grid.innerHTML = '';
                        
                        if (data.requests.length === 0) {{
                            grid.innerHTML = '<div style="text-align: center; padding: 50px; color: #666666;">No requests yet</div>';
                        }} else {{
                            data.requests.forEach(request => {{
                                const date = new Date(request.created_at + 'Z');
                                const formattedDate = date.toLocaleString(undefined, {{
                                    year: 'numeric',
                                    month: 'short',
                                    day: 'numeric',
                                    hour: '2-digit',
                                    minute: '2-digit',
                                    timeZoneName: 'short'
                                }});
                                
                                const statusClass = `status-${{request.status.toLowerCase()}}`;
                                const statusText = request.status.charAt(0).toUpperCase() + request.status.slice(1);
                                
                                grid.innerHTML += `
                                <div class="request-card" onclick="viewRequest('${{request.id}}', '${{request.type}}')">
                                    <div class="request-id">${{request.id}}</div>
                                    <div class="request-type">${{request.type}} • ${{request.subtype}}</div>
                                    <div class="request-title">${{request.title}}</div>
                                    <div class="request-meta">
                                        <div class="request-date">${{formattedDate}}</div>
                                        <div class="request-status ${{statusClass}}">${{statusText}}</div>
                                    </div>
                                </div>
                                `;
                            }});
                        }}
                    }} catch (error) {{
                        console.error('Error loading requests:', error);
                        showNotification('Failed to load requests', 'error');
                    }}
                }}
                
                function showAppealCategories() {{
                    currentFormType = 'appeal';
                    const formContainer = document.getElementById('formContainer');
                    formContainer.innerHTML = `
                        <div class="form-header">
                            <h2 class="form-title">Appeal</h2>
                            <p class="form-subtitle">Select appeal type</p>
                        </div>
                        <div class="category-grid" id="categoryGrid">
                        </div>
                    `;
                    
                    fetch('/api/appeal-types')
                        .then(r => r.json())
                        .then(categories => {{
                            const grid = document.getElementById('categoryGrid');
                            categories.forEach(cat => {{
                                grid.innerHTML += `
                                <div class="category-card" onclick="window.location.href='/dashboard/appeal/${{cat.id}}'">
                                    <div class="category-icon">⚖️</div>
                                    <div class="category-title">${{cat.name}}</div>
                                    <div class="category-desc">${{cat.description}}</div>
                                </div>
                                `;
                            }});
                        }});
                }}
                
                function showReportCategories() {{
                    currentFormType = 'report';
                    const formContainer = document.getElementById('formContainer');
                    formContainer.innerHTML = `
                        <div class="form-header">
                            <h2 class="form-title">Report</h2>
                            <p class="form-subtitle">Select report type</p>
                        </div>
                        <div class="category-grid" id="categoryGrid">
                        </div>
                    `;
                    
                    fetch('/api/report-types')
                        .then(r => r.json())
                        .then(categories => {{
                            const grid = document.getElementById('categoryGrid');
                            categories.forEach(cat => {{
                                grid.innerHTML += `
                                <div class="category-card" onclick="window.location.href='/dashboard/report/${{cat.id}}'">
                                    <div class="category-icon">⚠️</div>
                                    <div class="category-title">${{cat.name}}</div>
                                    <div class="category-desc">${{cat.description}}</div>
                                </div>
                                `;
                            }});
                        }});
                }}
                
                function showApplicationCategories() {{
                    currentFormType = 'application';
                    const formContainer = document.getElementById('formContainer');
                    formContainer.innerHTML = `
                        <div class="form-header">
                            <h2 class="form-title">Apply for Staff</h2>
                            <p class="form-subtitle">Select position</p>
                        </div>
                        <div class="category-grid" id="categoryGrid">
                        </div>
                    `;
                    
                    fetch('/api/application-types')
                        .then(r => r.json())
                        .then(categories => {{
                            const grid = document.getElementById('categoryGrid');
                            categories.forEach(cat => {{
                                grid.innerHTML += `
                                <div class="category-card" onclick="window.location.href='/dashboard/application/${{cat.id}}'">
                                    <div class="category-icon">👨‍💼</div>
                                    <div class="category-title">${{cat.name}}</div>
                                    <div class="category-desc">${{cat.description}}</div>
                                </div>
                                `;
                            }});
                        }});
                }}
                
                function loadForm(formType, categoryId) {{
                    currentFormType = formType;
                    currentCategory = categoryId;
                    
                    fetch(`/api/form/${{formType}}/${{categoryId}}`)
                        .then(r => r.json())
                        .then(data => {{
                            const formContainer = document.getElementById('formContainer');
                            
                            let formHTML = `
                            <div class="form-header">
                                <h2 class="form-title">${{data.title}}</h2>
                                <p class="form-subtitle">${{data.description}}</p>
                            </div>
                            <form id="submitForm" onsubmit="submitForm(event)">
                            `;
                            
                            if (formType === 'report') {{
                                formHTML += `
                                <div class="form-group">
                                    <label class="form-label">Target Username</label>
                                    <input type="text" class="form-input" name="target" required placeholder="Enter username...">
                                </div>
                                `;
                            }}
                            
                            data.questions.forEach((question, index) => {{
                                formHTML += `
                                <div class="form-group">
                                    <label class="form-label">${{question}}</label>
                                    <textarea class="form-textarea" name="q${{index}}" required placeholder="Your answer..."></textarea>
                                </div>
                                `;
                            }});
                            
                            formHTML += `
                                <input type="hidden" name="type" value="${{formType}}">
                                <input type="hidden" name="category" value="${{categoryId}}">
                                <button type="submit" class="form-submit">SUBMIT</button>
                            </form>
                            `;
                            
                            formContainer.innerHTML = formHTML;
                        }});
                }}
                
                async function submitForm(e) {{
                    e.preventDefault();
                    const form = e.target;
                    const formData = new FormData(form);
                    const submitBtn = form.querySelector('button[type="submit"]');
                    const originalText = submitBtn.textContent;
                    
                    submitBtn.textContent = 'SUBMITTING...';
                    submitBtn.disabled = true;
                    
                    try {{
                        const response = await fetch('/api/submit', {{
                            method: 'POST',
                            headers: {{'Content-Type': 'application/json'}},
                            body: JSON.stringify(Object.fromEntries(formData))
                        }});
                        
                        const result = await response.json();
                        if (result.success) {{
                            showNotification(`${{result.type}} #${{result.id}} submitted successfully!`, 'success');
                            setTimeout(() => {{
                                window.location.href = '/myrequests';
                            }}, 1500);
                        }} else {{
                            showNotification(`Failed to submit: ${{result.error}}`, 'error');
                            submitBtn.textContent = originalText;
                            submitBtn.disabled = false;
                        }}
                    }} catch (error) {{
                        showNotification('Network error. Please try again.', 'error');
                        submitBtn.textContent = originalText;
                        submitBtn.disabled = false;
                    }}
                }}
                
                function goBackFromForm() {{
                    const path = window.location.pathname;
                    const parts = path.split('/').filter(p => p);
                    
                    if (parts.length === 3) {{
                        window.location.href = `/dashboard/${{parts[1]}}`;
                    }} else if (parts.length === 2) {{
                        window.location.href = '/dashboard';
                    }} else {{
                        window.history.back();
                    }}
                }}
                
                function viewRequest(requestId, requestType) {{
                    showNotification('This request type cannot be viewed directly', 'error');
                }}
                
                function logout() {{
                    fetch('/logout');
                    window.location.href = '/home';
                }}
                
                function showNotification(message, type = 'success') {{
                    const notification = document.getElementById('notification');
                    const content = document.getElementById('notificationContent');
                    const icon = type === 'success' ? '✅' : '❌';
                    const color = type === 'success' ? '#00ff88' : '#ff4444';
                    
                    content.innerHTML = `${{icon}} ${{message}}`;
                    notification.style.borderColor = color;
                    notification.classList.add('show');
                    
                    setTimeout(() => {{
                        notification.classList.remove('show');
                    }}, 5000);
                }}
                
                document.addEventListener('keydown', (e) => {{
                    if (e.key === 'Escape') {{
                        closeAll();
                    }}
                }});
                
                function handleRoute() {{
                    const path = window.location.pathname;
                    
                    document.getElementById('dashboardEmbed').classList.remove('active');
                    document.getElementById('requestsEmbed').classList.remove('active');
                    document.getElementById('formEmbed').classList.remove('active');
                    document.getElementById('overlay').classList.remove('active');
                    
                    if (path === '/' || path === '/home') {{
                    }} else if (path === '/dashboard') {{
                        document.getElementById('dashboardEmbed').classList.add('active');
                        document.getElementById('overlay').classList.add('active');
                    }} else if (path === '/myrequests') {{
                        document.getElementById('requestsEmbed').classList.add('active');
                        loadMyRequests();
                    }} else if (path.startsWith('/dashboard/')) {{
                        const parts = path.split('/').filter(p => p);
                        if (parts.length === 2) {{
                            showCategories(parts[1]);
                        }} else if (parts.length === 3) {{
                            loadForm(parts[1], parts[2]);
                        }}
                        document.getElementById('formEmbed').classList.add('active');
                    }}
                }}
                
                function showCategories(formType) {{
                    currentFormType = formType;
                    const formContainer = document.getElementById('formContainer');
                    const titles = {{
                        'appeal': 'Appeal',
                        'report': 'Report', 
                        'application': 'Apply for Staff'
                    }};
                    const subtitles = {{
                        'appeal': 'Select appeal type',
                        'report': 'Select report type',
                        'application': 'Select position'
                    }};
                    
                    formContainer.innerHTML = `
                        <div class="form-header">
                            <h2 class="form-title">${{titles[formType]}}</h2>
                            <p class="form-subtitle">${{subtitles[formType]}}</p>
                        </div>
                        <div class="category-grid" id="categoryGrid"></div>
                    `;
                    
                    fetch(`/api/${{formType}}-types`)
                        .then(r => r.json())
                        .then(categories => {{
                            const grid = document.getElementById('categoryGrid');
                            categories.forEach(cat => {{
                                grid.innerHTML += `
                                <div class="category-card" onclick="window.location.href='/dashboard/${{formType}}/${{cat.id}}'">
                                    <div class="category-icon">${{getIcon(formType)}}</div>
                                    <div class="category-title">${{cat.name}}</div>
                                    <div class="category-desc">${{cat.description}}</div>
                                </div>
                                `;
                            }});
                        }});
                }}
                
                function getIcon(formType) {{
                    const icons = {{
                        'appeal': '⚖️',
                        'report': '⚠️',
                        'application': '👨‍💼'
                    }};
                    return icons[formType] || '📝';
                }}
                
                window.addEventListener('DOMContentLoaded', handleRoute);
                window.addEventListener('popstate', handleRoute);
                
                document.querySelectorAll('.sidebar-item[href]').forEach(link => {{
                    link.addEventListener('click', (e) => {{
                        if (link.target === '_blank') return;
                        e.preventDefault();
                        window.history.pushState(null, '', link.getAttribute('href'));
                        handleRoute();
                    }});
                }});
            </script>
        </body>
        </html>
        '''
        return html

    def setup_routes(self):
        @self.app.get("/")
        async def root():
            return RedirectResponse(url="/home")
        
        @self.app.get("/home")
        async def index(request: Request):
            session = self.get_session(request)
            
            server_online = await self.check_server_status()
            status_text = "Online" if server_online else "Offline"
            
            html = self.get_base_html(f'''
            <div class="logo-container">
                <img src="{self.bot.user.avatar.url if self.bot.user.avatar else 'https://cdn.discordapp.com/embed/avatars/0.png'}" 
                     alt="Onyln Logo">
            </div>
            
            <h1 class="brand-text">ONYLN</h1>
            
            <div class="status-badge">
                <span class="status-dot" style="background-color: {'#00ff00' if server_online else '#ff0000'}; box-shadow: 0 0 10px {'#00ff00' if server_online else '#ff0000'};"></span> 
                Server is {status_text}
            </div>
            
            <div class="connection-details">
                <div class="info-row"><span class="label">IP:</span> {self.config['server_ip']}</div>
                <div class="info-row"><span class="label">PORT:</span> {self.config['server_port']}</div>
            </div>
            ''', session)
            return HTMLResponse(content=html)

        @self.app.get("/dashboard")
        async def dashboard(request: Request):
            session = self.get_session(request)
            if not session:
                return RedirectResponse(url="/login")
            
            html = self.get_base_html(f'''
            <div class="logo-container">
                <img src="{self.bot.user.avatar.url if self.bot.user.avatar else 'https://cdn.discordapp.com/embed/avatars/0.png'}" 
                     alt="Onyln Logo">
            </div>
            
            <h1 class="brand-text">ONYLN</h1>
            
            <div class="status-badge">
                <span class="status-dot" style="background-color: #ff0000; box-shadow: 0 0 10px #ff0000;"></span> 
                Server is Loading...
            </div>
            
            <div class="connection-details">
                <div class="info-row"><span class="label">IP:</span> {self.config['server_ip']}</div>
                <div class="info-row"><span class="label">PORT:</span> {self.config['server_port']}</div>
            </div>
            ''', session)
            return HTMLResponse(content=html)

        @self.app.get("/myrequests")
        async def my_requests(request: Request):
            session = self.get_session(request)
            if not session:
                return RedirectResponse(url="/login")
            
            html = self.get_base_html(f'''
            <div class="logo-container">
                <img src="{self.bot.user.avatar.url if self.bot.user.avatar else 'https://cdn.discordapp.com/embed/avatars/0.png'}" 
                     alt="Onyln Logo">
            </div>
            
            <h1 class="brand-text">ONYLN</h1>
            
            <div class="status-badge">
                <span class="status-dot" style="background-color: #ff0000; box-shadow: 0 0 10px #ff0000;"></span> 
                Server is Loading...
            </div>
            
            <div class="connection-details">
                <div class="info-row"><span class="label">IP:</span> {self.config['server_ip']}</div>
                <div class="info-row"><span class="label">PORT:</span> {self.config['server_port']}</div>
            </div>
            ''', session)
            return HTMLResponse(content=html)

        @self.app.get("/dashboard/{form_type}")
        async def form_categories(request: Request, form_type: str):
            session = self.get_session(request)
            if not session:
                return RedirectResponse(url="/login")
            
            html = self.get_base_html(f'''
            <div class="logo-container">
                <img src="{self.bot.user.avatar.url if self.bot.user.avatar else 'https://cdn.discordapp.com/embed/avatars/0.png'}" 
                     alt="Onyln Logo">
            </div>
            
            <h1 class="brand-text">ONYLN</h1>
            
            <div class="status-badge">
                <span class="status-dot" style="background-color: #ff0000; box-shadow: 0 0 10px #ff0000;"></span> 
                Server is Loading...
            </div>
            
            <div class="connection-details">
                <div class="info-row"><span class="label">IP:</span> {self.config['server_ip']}</div>
                <div class="info-row"><span class="label">PORT:</span> {self.config['server_port']}</div>
            </div>
            ''', session)
            return HTMLResponse(content=html)

        @self.app.get("/dashboard/{form_type}/{category_id}")
        async def form_page(request: Request, form_type: str, category_id: str):
            session = self.get_session(request)
            if not session:
                return RedirectResponse(url="/login")
            
            html = self.get_base_html(f'''
            <div class="logo-container">
                <img src="{self.bot.user.avatar.url if self.bot.user.avatar else 'https://cdn.discordapp.com/embed/avatars/0.png'}" 
                     alt="Onyln Logo">
            </div>
            
            <h1 class="brand-text">ONYLN</h1>
            
            <div class="status-badge">
                <span class="status-dot" style="background-color: #ff0000; box-shadow: 0 0 10px #ff0000;"></span> 
                Server is Loading...
            </div>
            
            <div class="connection-details">
                <div class="info-row"><span class="label">IP:</span> {self.config['server_ip']}</div>
                <div class="info-row"><span class="label">PORT:</span> {self.config['server_port']}</div>
            </div>
            ''', session)
            return HTMLResponse(content=html)

        @self.app.get("/login")
        async def login():
            params = {'client_id': self.config['discord_client_id'], 
                     'redirect_uri': self.config['discord_redirect_uri'], 
                     'response_type': 'code', 
                     'scope': 'identify'}
            url = f"https://discord.com/api/oauth2/authorize?{urlencode(params)}"
            return RedirectResponse(url=url)

        @self.app.get("/auth/callback")
        async def auth_callback(request: Request, code: str = None):
            if not code: 
                return RedirectResponse(url="/home")
            
            token_data = {
                'client_id': self.config['discord_client_id'],
                'client_secret': self.config['discord_client_secret'],
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': self.config['discord_redirect_uri'],
                'scope': 'identify'
            }
            
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post('https://discord.com/api/oauth2/token', data=token_data) as resp:
                        token_response = await resp.json()
                    
                    if 'access_token' not in token_response:
                        return RedirectResponse(url="/home")
                    
                    headers = {'Authorization': f'Bearer {token_response["access_token"]}'}
                    async with session.get('https://discord.com/api/users/@me', headers=headers) as resp:
                        user_data = await resp.json()
                    
                    avatar_url = f"https://cdn.discordapp.com/avatars/{user_data['id']}/{user_data['avatar']}.png" if user_data.get('avatar') else None
                    
                    self.create_user(
                        user_data['id'],
                        f"{user_data['username']}#{user_data['discriminator']}",
                        avatar_url,
                        token_response['access_token'],
                        token_response['refresh_token'],
                        asyncio.get_event_loop().time() + token_response['expires_in']
                    )
                    
                    session_id = self.create_session({
                        'id': user_data['id'],
                        'username': f"{user_data['username']}#{user_data['discriminator']}",
                        'avatar': avatar_url
                    })
                    
                    response = RedirectResponse(url="/home")
                    response.set_cookie(key="session_id", value=session_id, httponly=True, max_age=30*24*60*60)
                    return response
                    
            except Exception as e:
                print(f"Auth error: {e}")
                return RedirectResponse(url="/home")

        @self.app.get("/logout")
        async def logout(request: Request):
            session_id = request.cookies.get('session_id')
            if session_id:
                self.delete_session(session_id)
            response = RedirectResponse(url="/home")
            response.delete_cookie(key="session_id")
            return response

        @self.app.get("/api/my-requests")
        async def get_my_requests(request: Request):
            session = self.get_session(request)
            if not session:
                return JSONResponse({'error': 'Unauthorized'}, status_code=401)
            
            requests = self.get_user_requests(session['id'])
            return JSONResponse({'requests': requests})

        @self.app.get("/api/appeal-types")
        async def get_appeal_types():
            categories = []
            for cat_id, cat_data in self.config['appeal_types'].items():
                categories.append({
                    'id': cat_id,
                    'name': cat_data['name'],
                    'description': f"Appeal a {cat_id.replace('-', ' ')}"
                })
            return JSONResponse(categories)

        @self.app.get("/api/report-types")
        async def get_report_types():
            categories = []
            for cat_id, cat_data in self.config['report_types'].items():
                categories.append({
                    'id': cat_id,
                    'name': cat_data['name'],
                    'description': f"Submit a {cat_id.replace('-', ' ')} report"
                })
            return JSONResponse(categories)

        @self.app.get("/api/application-types")
        async def get_application_types():
            categories = []
            for cat_id, cat_data in self.config['application_types'].items():
                categories.append({
                    'id': cat_id,
                    'name': cat_data['name'],
                    'description': f"Apply for {cat_id.replace('-', ' ')} position"
                })
            return JSONResponse(categories)

        @self.app.get("/api/form/{form_type}/{category_id}")
        async def get_form(form_type: str, category_id: str):
            if form_type == 'appeal':
                cat_data = self.config['appeal_types'].get(category_id)
                title = f"Create {cat_data['name']}"
                desc = "Please answer all questions honestly"
                questions = cat_data['questions']
                
            elif form_type == 'report':
                cat_data = self.config['report_types'].get(category_id)
                title = f"Create {cat_data['name']}"
                desc = "Please provide accurate information and evidence"
                questions = cat_data['questions']
                
            elif form_type == 'application':
                cat_data = self.config['application_types'].get(category_id)
                title = f"Apply for {cat_data['name']}"
                desc = "Please answer all questions thoroughly"
                questions = cat_data['questions']
                
            else:
                return JSONResponse({'error': 'Invalid form type'}, status_code=400)
            
            return JSONResponse({
                'title': title,
                'description': desc,
                'questions': questions
            })

        @self.app.post("/api/submit")
        async def submit_form(request: Request):
            session = self.get_session(request)
            if not session:
                return JSONResponse({'success': False, 'error': 'Please login first'})
            
            try:
                data = await request.json()
                form_type = data.get('type')
                category = data.get('category')
                
                if not form_type or not category:
                    return JSONResponse({'success': False, 'error': 'Invalid data'})
                
                answers = []
                for key, value in data.items():
                    if key.startswith('q'):
                        answers.append(value)
                
                if form_type == 'appeal':
                    appeal_id = self.create_appeal(
                        session['id'],
                        session['username'],
                        category,
                        answers
                    )
                    
                    await self.send_to_discord('appeal', appeal_id, {
                        'type': self.config['appeal_types'][category]['name'],
                        'username': session['username'],
                        'answers': answers
                    })
                    
                    return JSONResponse({'success': True, 'type': 'Appeal', 'id': appeal_id})
                
                elif form_type == 'report':
                    target = data.get('target', 'Unknown')
                    report_id = self.create_report(
                        session['id'],
                        session['username'],
                        category,
                        target,
                        answers
                    )
                    
                    await self.send_to_discord('report', report_id, {
                        'type': self.config['report_types'][category]['name'],
                        'username': session['username'],
                        'target': target,
                        'answers': answers
                    })
                    
                    return JSONResponse({'success': True, 'type': 'Report', 'id': report_id})
                
                elif form_type == 'application':
                    app_id = self.create_application(
                        session['id'],
                        session['username'],
                        category,
                        answers
                    )
                    
                    await self.send_to_discord('application', app_id, {
                        'type': self.config['application_types'][category]['name'],
                        'username': session['username'],
                        'answers': answers
                    })
                    
                    return JSONResponse({'success': True, 'type': 'Application', 'id': app_id})
                
                else:
                    return JSONResponse({'success': False, 'error': 'Invalid form type'})
                    
            except Exception as e:
                print(f"Submit error: {e}")
                return JSONResponse({'success': False, 'error': str(e)})

    @commands.Cog.listener()
    async def on_ready(self):
        print(f"\n{'='*50}")
        print(f"ONYLN Portal Ready!")
        print(f"Portal URL: http://onyln.fun:{self.config['website_port']}")
        print(f"Server: {self.config['server_ip']}:{self.config['server_port']}")
        print(f"{'='*50}\n")
        
        config = uvicorn.Config(
            app=self.app,
            host="0.0.0.0",
            port=self.config['website_port'],
            loop="asyncio"
        )
        server = uvicorn.Server(config)
        self.server_task = asyncio.create_task(server.serve())

async def setup(bot):
    await bot.add_cog(PortalCog(bot))