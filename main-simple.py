from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
import yt_dlp
import os
import tempfile
import uuid
from typing import Dict, Any
import asyncio
import subprocess
import json

app = FastAPI(title="YouTube Downloader API - Simple", version="1.0.0")

# Enable CORS for all origins (simplified for deployment)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global storage for download tasks (in production, use Redis or database)
download_tasks: Dict[str, Dict[str, Any]] = {}

@app.get("/")
async def root():
    return {"message": "YouTube Downloader API is running!", "status": "healthy"}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "ffmpeg_available": check_ffmpeg(),
        "version": "1.0.0-simple"
    }

def check_ffmpeg():
    """Check if FFmpeg is available"""
    try:
        result = subprocess.run(['ffmpeg', '-version'], 
                              capture_output=True, text=True, timeout=10)
        return result.returncode == 0
    except:
        return False

@app.post("/analyze-url")
async def analyze_url_only(request: dict):
    """Analyze YouTube URL and return available formats"""
    try:
        url = request.get('url', '').strip()
        if not url:
            raise HTTPException(status_code=400, detail="URL is required")
        
        # Simple yt-dlp options for analysis only
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
        }
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            # Extract basic video info
            video_info = {
                'title': info.get('title', 'Unknown'),
                'duration': info.get('duration', 0),
                'view_count': info.get('view_count', 0),
                'thumbnail': info.get('thumbnail', ''),
                'formats_available': ['360p', '480p', '720p', '1080p']  # Simplified
            }
            
            return {"video_info": video_info}
            
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error analyzing video: {str(e)}")

@app.post("/analyze")
async def analyze_and_prepare(request: dict):
    """Analyze video and prepare for download"""
    try:
        url = request.get('url', '').strip()
        format_type = request.get('format', 'mp4')
        quality = request.get('quality', '720p')
        
        if not url:
            raise HTTPException(status_code=400, detail="URL is required")
        
        # Generate download ID
        download_id = str(uuid.uuid4())
        
        # Simple yt-dlp options for analysis
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
        }
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            video_info = {
                'title': info.get('title', 'Unknown'),
                'duration': info.get('duration', 0),
                'view_count': info.get('view_count', 0),
                'thumbnail': info.get('thumbnail', ''),
                'formats_available': ['360p', '480p', '720p', '1080p']
            }
            
            # Initialize download task
            download_tasks[download_id] = {
                'status': 'ready',
                'progress': 0,
                'url': url,
                'format': format_type,
                'quality': quality,
                'video_info': video_info
            }
            
            # Start download in background
            asyncio.create_task(download_video_simple(download_id, url, format_type, quality))
            
            return {
                "download_id": download_id,
                "video_info": video_info,
                "estimated_size": "Unknown"
            }
            
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error preparing download: {str(e)}")

async def download_video_simple(download_id: str, url: str, format_type: str, quality: str):
    """Simple download function"""
    try:
        download_tasks[download_id]['status'] = 'downloading'
        download_tasks[download_id]['progress'] = 10
        
        # Create temp directory
        temp_dir = tempfile.mkdtemp()
        
        # Simple yt-dlp options
        if format_type == 'mp3':
            ydl_opts = {
                'format': 'bestaudio/best',
                'outtmpl': os.path.join(temp_dir, f'{download_id}.%(ext)s'),
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
            }
        else:  # mp4
            ydl_opts = {
                'format': 'best[height<=720]/best',
                'outtmpl': os.path.join(temp_dir, f'{download_id}.%(ext)s'),
            }
        
        download_tasks[download_id]['progress'] = 50
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        
        # Find downloaded file
        files = [f for f in os.listdir(temp_dir) if download_id in f]
        if files:
            download_tasks[download_id]['status'] = 'completed'
            download_tasks[download_id]['progress'] = 100
            download_tasks[download_id]['filename'] = files[0]
            download_tasks[download_id]['filepath'] = os.path.join(temp_dir, files[0])
        else:
            raise Exception("Download failed - no file found")
            
    except Exception as e:
        download_tasks[download_id]['status'] = 'error'
        download_tasks[download_id]['error'] = str(e)

@app.get("/status/{download_id}")
async def get_download_status(download_id: str):
    """Get download status"""
    if download_id not in download_tasks:
        raise HTTPException(status_code=404, detail="Download not found")
    
    return download_tasks[download_id]

@app.get("/file/{download_id}")
async def download_file(download_id: str):
    """Download the completed file"""
    if download_id not in download_tasks:
        raise HTTPException(status_code=404, detail="Download not found")
    
    task = download_tasks[download_id]
    if task['status'] != 'completed':
        raise HTTPException(status_code=400, detail="Download not completed")
    
    filepath = task['filepath']
    filename = task['filename']
    
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    
    def iterfile(file_path: str):
        with open(file_path, mode="rb") as file_like:
            yield from file_like
    
    return StreamingResponse(
        iterfile(filepath),
        media_type='application/octet-stream',
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@app.delete("/cleanup/{download_id}")
async def cleanup_download(download_id: str):
    """Cleanup download files"""
    if download_id in download_tasks:
        task = download_tasks[download_id]
        if 'filepath' in task:
            try:
                os.remove(task['filepath'])
                # Remove temp directory if empty
                temp_dir = os.path.dirname(task['filepath'])
                if os.path.exists(temp_dir) and not os.listdir(temp_dir):
                    os.rmdir(temp_dir)
            except:
                pass
        del download_tasks[download_id]
    
    return {"message": "Cleanup completed"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
