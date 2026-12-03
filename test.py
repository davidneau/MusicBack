import os
from dotenv import load_dotenv
from googleapiclient.discovery import build

load_dotenv()

youtube = build("youtube", "v3", developerKey=os.environ['YOUTUBE_API_KEY'])
