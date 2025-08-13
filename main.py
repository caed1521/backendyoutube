from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, HttpUrl
import yt_dlp
import os
import tempfile
import uuid
import asyncio
from typing import Optional, Dict, Any
import re
from pathlib import Path
import json
import shutil
import subprocess

app = FastAPI(title="YouTube Downloader API", version="1.0.0")

# Enable CORS for frontend
# Get allowed origins from environment variable or use defaults
import os
allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://127.0.0.1:56800").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins + ["https://*.netlify.app", "https://*.netlify.com"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

# Request/Response models
class DownloadRequest(BaseModel):
    url: HttpUrl
    format: str  # "mp3" or "mp4"
    quality: Optional[str] = "720p"  # Only for mp4

class VideoInfo(BaseModel):
    id: str
    title: str
    thumbnail: str
    duration: str
    views: str
    uploader: str
    formats_available: Dict[str, Any]

class DownloadResponse(BaseModel):
    download_id: str
    video_info: VideoInfo
    estimated_size: str
    status: str

# Global storage for download tasks
download_tasks: Dict[str, Dict] = {}
temp_dir = tempfile.mkdtemp()

def check_ffmpeg():
    """Check if FFmpeg is available"""
    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False

# Check FFmpeg availability on startup
ffmpeg_available = check_ffmpeg()

def clean_filename(filename: str) -> str:
    """Clean filename to be safe for filesystem"""
    # Remove or replace invalid characters
    filename = re.sub(r'[<>:"/\\|?*]', '', filename)
    filename = re.sub(r'\s+', ' ', filename).strip()
    return filename[:100]  # Limit length

def get_video_info(url: str) -> Dict[str, Any]:
    """Extract video information without downloading"""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': False,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
            
            # Get available formats with detailed analysis
            formats_available = {
                'mp3': True,
                'mp4': {}
            }
            
            # Extract available video qualities with better filtering
            if 'formats' in info:
                quality_set = set()
                for fmt in info['formats']:
                    # Only include video formats with valid height
                    if (fmt.get('vcodec') != 'none' and 
                        fmt.get('height') and 
                        fmt.get('height') > 0 and
                        fmt.get('ext') in ['mp4', 'webm', 'mkv']):
                        
                        height = fmt['height']
                        quality = f"{height}p"
                        
                        # Add to set to avoid duplicates
                        quality_set.add(height)
                        
                        if quality not in formats_available['mp4']:
                            formats_available['mp4'][quality] = {
                                'filesize': fmt.get('filesize', 0),
                                'ext': fmt.get('ext', 'mp4'),
                                'fps': fmt.get('fps', 30),
                                'vcodec': fmt.get('vcodec', 'unknown')
                            }
                
                # Sort qualities and add common quality labels
                sorted_qualities = sorted(quality_set, reverse=True)
                quality_labels = {}
                
                for height in sorted_qualities:
                    quality = f"{height}p"
                    if height >= 2160:
                        quality_labels[quality] = f"{quality} (4K)"
                    elif height >= 1440:
                        quality_labels[quality] = f"{quality} (2K)"
                    elif height >= 1080:
                        quality_labels[quality] = f"{quality} (Full HD)"
                    elif height >= 720:
                        quality_labels[quality] = f"{quality} (HD)"
                    elif height >= 480:
                        quality_labels[quality] = f"{quality} (SD)"
                    else:
                        quality_labels[quality] = quality
                
                # Update formats with labels
                for quality in formats_available['mp4']:
                    if quality in quality_labels:
                        formats_available['mp4'][quality]['label'] = quality_labels[quality]
            
            # Format duration
            duration = info.get('duration', 0)
            if duration:
                minutes = duration // 60
                seconds = duration % 60
                duration_str = f"{minutes}:{seconds:02d}"
            else:
                duration_str = "Unknown"
            
            # Format view count
            view_count = info.get('view_count', 0)
            if view_count >= 1000000:
                views_str = f"{view_count/1000000:.1f}M visualizaciones"
            elif view_count >= 1000:
                views_str = f"{view_count/1000:.1f}K visualizaciones"
            else:
                views_str = f"{view_count} visualizaciones"
            
            return {
                'id': info.get('id', ''),
                'title': info.get('title', 'Unknown Title'),
                'thumbnail': info.get('thumbnail', ''),
                'duration': duration_str,
                'views': views_str,
                'uploader': info.get('uploader', 'Unknown Channel'),
                'formats_available': formats_available,
                'original_info': info
            }
            
        except Exception as e:
            print(f"ERROR in get_video_info: {str(e)}")
            print(f"URL: {url}")
            raise HTTPException(status_code=400, detail=f"Error extracting video info: {str(e)}")

def estimate_file_size(video_info: Dict, format_type: str, quality: str = None) -> str:
    """Estimate file size based on video info and format"""
    duration = video_info['original_info'].get('duration', 180)  # Default 3 minutes
    
    if format_type == 'mp3':
        # Estimate MP3 size (128kbps average)
        size_mb = (duration * 128 * 1000) / (8 * 1024 * 1024)
        return f"{size_mb:.1f} MB"
    
    elif format_type == 'mp4':
        # Estimate MP4 size based on quality
        quality_multipliers = {
            '240p': 0.5,
            '360p': 1.0,
            '480p': 1.8,
            '720p': 3.5,
            '1080p': 7.0
        }
        multiplier = quality_multipliers.get(quality, 2.0)
        size_mb = duration * multiplier * 0.5  # Rough estimation
        return f"{size_mb:.1f} MB"
    
    return "Unknown"

async def download_video_task(download_id: str, url: str, format_type: str, quality: str = None):
    """Background task to download video"""
    try:
        download_tasks[download_id]['status'] = 'downloading'
        download_tasks[download_id]['progress'] = 0
        
        # Check FFmpeg availability
        if not ffmpeg_available:
            download_tasks[download_id]['status'] = 'error'
            download_tasks[download_id]['error'] = 'FFmpeg is required but not found. Please install FFmpeg.'
            return
        
        # Progress hook for tracking download progress
        def progress_hook(d):
            print(f"=== PROGRESS HOOK CALLED ===")
            print(f"Status: {d.get('status', 'unknown')}")
            print(f"Full data: {d}")
            try:
                # Always update progress, even if we can't calculate it precisely
                if d.get('status') == 'downloading':
                    progress = 0
                    
                    # Try multiple ways to get progress
                    if 'total_bytes' in d and d['total_bytes'] and d['total_bytes'] > 0:
                        progress = (d.get('downloaded_bytes', 0) / d['total_bytes']) * 100
                        print(f"Progress from total_bytes: {progress}%")
                    elif 'total_bytes_estimate' in d and d['total_bytes_estimate'] and d['total_bytes_estimate'] > 0:
                        progress = (d.get('downloaded_bytes', 0) / d['total_bytes_estimate']) * 100
                        print(f"Progress from total_bytes_estimate: {progress}%")
                    elif '_percent_str' in d:
                        percent_str = d['_percent_str'].strip().replace('%', '')
                        try:
                            progress = float(percent_str)
                            print(f"Progress from _percent_str: {progress}%")
                        except:
                            progress = 10  # At least show some progress
                    else:
                        # If we can't calculate progress, at least show we're downloading
                        current_progress = download_tasks[download_id].get('progress', 0)
                        progress = min(current_progress + 5, 90)  # Increment slowly
                        print(f"Progress incremental: {progress}%")
                    
                    download_tasks[download_id]['progress'] = min(max(progress, 5), 95)
                    print(f"=== PROGRESS UPDATED: {download_tasks[download_id]['progress']}% ===")
                    
                elif d.get('status') == 'finished':
                    download_tasks[download_id]['progress'] = 95
                    download_tasks[download_id]['status'] = 'processing'
                    print(f"=== DOWNLOAD FINISHED, STARTING PROCESSING ===")
                
                elif d.get('status') == 'error':
                    download_tasks[download_id]['status'] = 'error'
                    download_tasks[download_id]['error'] = str(d.get('error', 'Download error'))
                    print(f"=== DOWNLOAD ERROR: {d.get('error', 'Unknown error')} ===")
                    
            except Exception as e:
                print(f"=== ERROR IN PROGRESS HOOK: {e} ===")
                # Don't let progress hook errors stop the download
        
        # Set up yt-dlp options - improved MP3 configuration
        if format_type == 'mp3':
            print(f"Configuring MP3 download for {download_id}")
            ydl_opts = {
                'format': 'bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best',
                'outtmpl': os.path.join(temp_dir, f'{download_id}.%(ext)s'),
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
                'progress_hooks': [progress_hook],
                'extractaudio': True,
                'audioformat': 'mp3',
                'audioquality': '192K',
            }
        else:  # mp4 - Precise quality selection
            height = int(quality.replace('p', '')) if quality else 720
            
            # Very specific format selection to prioritize exact quality
            format_selectors = [
                f'bestvideo[height={height}]+bestaudio[ext=m4a]/bestvideo[height={height}]+bestaudio',  # Exact quality + audio
                f'bestvideo[height<={height}][height>={height-100}]+bestaudio[ext=m4a]/bestvideo[height<={height}][height>={height-100}]+bestaudio',  # Close to target quality + audio
                f'best[height={height}]',  # Exact quality single file
                f'best[height<={height}][height>={height-100}]',  # Close to target quality single file
                f'bestvideo[height<={height}]+bestaudio',  # Any video at or below target + audio
                f'best[height<={height}]',  # Any single file at or below target
                'best'  # Final fallback
            ]
            format_string = '/'.join(format_selectors)
            
            print(f"Using format string for {quality}: {format_string}")
            
            ydl_opts = {
                'format': format_string,
                'outtmpl': os.path.join(temp_dir, f'{download_id}.%(ext)s'),
                'merge_output_format': 'mp4',
                'progress_hooks': [progress_hook],
            }
        
        # Download the video/audio
        print(f"Starting download for {download_id} with format {format_type} quality {quality}")
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            try:
                # Extract info to see what format will be selected
                info = ydl.extract_info(url, download=False)
                
                # Log the selected format for debugging
                if 'formats' in info:
                    print(f"Available formats: {len(info['formats'])}")
                    
                    if format_type == 'mp3':
                        # Show audio formats for MP3
                        audio_formats = [f for f in info['formats'] if f.get('vcodec') == 'none']
                        print(f"Audio formats available: {len(audio_formats)}")
                        for i, fmt in enumerate(audio_formats[:3]):
                            ext = fmt.get('ext', 'N/A')
                            acodec = fmt.get('acodec', 'N/A')
                            abr = fmt.get('abr', 'N/A')
                            print(f"Audio format {i}: {ext}, {acodec}, {abr}kbps")
                    else:
                        # Show video formats for MP4
                        for i, fmt in enumerate(info['formats'][:5]):
                            height = fmt.get('height', 'N/A')
                            ext = fmt.get('ext', 'N/A')
                            vcodec = fmt.get('vcodec', 'N/A')
                            print(f"Format {i}: {height}p, {ext}, {vcodec}")
                
                # Download the video/audio
                print(f"Starting actual download...")
                ydl.download([url])
                
                # Find the downloaded file
                downloaded_files = [f for f in os.listdir(temp_dir) if download_id in f]
                print(f"Downloaded files found: {downloaded_files}")
                
                if downloaded_files:
                    # Use the first file found
                    final_filename = downloaded_files[0]
                    final_path = os.path.join(temp_dir, final_filename)
                    
                    # For MP3, ensure the file has the correct extension
                    if format_type == 'mp3' and not final_filename.endswith('.mp3'):
                        # Look for the MP3 file that should have been created by FFmpeg
                        mp3_files = [f for f in downloaded_files if f.endswith('.mp3')]
                        if mp3_files:
                            final_filename = mp3_files[0]
                            final_path = os.path.join(temp_dir, final_filename)
                            print(f"Found MP3 file: {final_filename}")
                        else:
                            # If no MP3 found, there might be an issue with FFmpeg conversion
                            print(f"Warning: Expected MP3 file not found. Available files: {downloaded_files}")
                    
                    # Verify file exists and has content
                    if os.path.exists(final_path) and os.path.getsize(final_path) > 0:
                        download_tasks[download_id]['status'] = 'completed'
                        download_tasks[download_id]['progress'] = 100
                        download_tasks[download_id]['filename'] = final_filename
                        download_tasks[download_id]['filepath'] = final_path
                        print(f"Download completed: {final_filename} ({os.path.getsize(final_path)} bytes)")
                        
                        # Additional verification for MP3 files
                        if format_type == 'mp3':
                            if final_filename.endswith('.mp3'):
                                print(f"MP3 conversion successful")
                            else:
                                print(f"Warning: File doesn't have MP3 extension: {final_filename}")
                    else:
                        download_tasks[download_id]['status'] = 'error'
                        download_tasks[download_id]['error'] = 'Downloaded file is empty or corrupted'
                else:
                    download_tasks[download_id]['status'] = 'error'
                    download_tasks[download_id]['error'] = 'Downloaded file not found'
                    
            except Exception as download_error:
                print(f"Download error for {download_id}: {str(download_error)}")
                download_tasks[download_id]['status'] = 'error'
                download_tasks[download_id]['error'] = f'Download failed: {str(download_error)}'
            
    except Exception as e:
        download_tasks[download_id]['status'] = 'error'
        download_tasks[download_id]['error'] = str(e)

@app.get("/")
async def root():
    return {"message": "YouTube Downloader API is running!", "status": "healthy"}

@app.get("/health")
async def health_check():
    """Health check endpoint for Railway"""
    return {
        "status": "healthy",
        "ffmpeg_available": check_ffmpeg(),
        "version": "1.0.0"
    }

@app.post("/analyze-url")
async def analyze_url_only(request: dict):
    """Analyze video URL to get available qualities without preparing download"""
    try:
        url = request.get('url')
        if not url:
            raise HTTPException(status_code=400, detail="URL is required")
        
        # Validate YouTube URL
        if not re.match(r'^https?://(www\.)?(youtube\.com|youtu\.be)/', url):
            raise HTTPException(status_code=400, detail="Invalid YouTube URL")
        
        # Get video information
        video_info = get_video_info(url)
        
        return {
            "video_info": {
                "id": video_info['id'],
                "title": video_info['title'],
                "thumbnail": video_info['thumbnail'],
                "duration": video_info['duration'],
                "views": video_info['views'],
                "uploader": video_info['uploader'],
                "formats_available": video_info['formats_available']
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error analyzing video: {str(e)}")

@app.post("/analyze", response_model=DownloadResponse)
async def analyze_video(request: DownloadRequest):
    """Analyze video and prepare for download"""
    try:
        # Validate YouTube URL
        url_str = str(request.url)
        if not re.match(r'^https?://(www\.)?(youtube\.com|youtu\.be)/', url_str):
            raise HTTPException(status_code=400, detail="Invalid YouTube URL")
        
        # Get video information
        video_info = get_video_info(url_str)
        
        # Generate download ID
        download_id = str(uuid.uuid4())
        
        # Estimate file size
        estimated_size = estimate_file_size(video_info, request.format, request.quality)
        
        # Store download task info
        download_tasks[download_id] = {
            'url': url_str,
            'format': request.format,
            'quality': request.quality,
            'video_info': video_info,
            'status': 'ready',
            'created_at': asyncio.get_event_loop().time()
        }
        
        return DownloadResponse(
            download_id=download_id,
            video_info=VideoInfo(
                id=video_info['id'],
                title=video_info['title'],
                thumbnail=video_info['thumbnail'],
                duration=video_info['duration'],
                views=video_info['views'],
                uploader=video_info['uploader'],
                formats_available=video_info['formats_available']
            ),
            estimated_size=estimated_size,
            status="ready"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error analyzing video: {str(e)}")

@app.post("/download/{download_id}")
async def start_download(download_id: str, background_tasks: BackgroundTasks):
    """Start the download process"""
    if download_id not in download_tasks:
        raise HTTPException(status_code=404, detail="Download ID not found")
    
    task_info = download_tasks[download_id]
    if task_info['status'] != 'ready':
        raise HTTPException(status_code=400, detail=f"Download already {task_info['status']}")
    
    # Start background download task
    background_tasks.add_task(
        download_video_task,
        download_id,
        task_info['url'],
        task_info['format'],
        task_info['quality']
    )
    
    return {"message": "Download started", "download_id": download_id}

@app.get("/status/{download_id}")
async def get_download_status(download_id: str):
    """Get download status"""
    if download_id not in download_tasks:
        raise HTTPException(status_code=404, detail="Download ID not found")
    
    task_info = download_tasks[download_id]
    return {
        "download_id": download_id,
        "status": task_info['status'],
        "progress": task_info.get('progress', 0),
        "error": task_info.get('error'),
        "filename": task_info.get('filename')
    }

@app.get("/file/{download_id}")
async def download_file(download_id: str):
    """Download the processed file"""
    if download_id not in download_tasks:
        raise HTTPException(status_code=404, detail="Download ID not found")
    
    task_info = download_tasks[download_id]
    if task_info['status'] != 'completed':
        raise HTTPException(status_code=400, detail="Download not completed")
    
    filepath = task_info.get('filepath')
    if not filepath or not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    
    # Clean filename for download
    original_title = task_info['video_info']['title']
    clean_title = clean_filename(original_title)
    file_ext = task_info['format']
    download_filename = f"{clean_title}.{file_ext}"
    
    return FileResponse(
        filepath,
        filename=download_filename,
        media_type='application/octet-stream'
    )

@app.delete("/cleanup/{download_id}")
async def cleanup_download(download_id: str):
    """Clean up downloaded files"""
    if download_id in download_tasks:
        task_info = download_tasks[download_id]
        filepath = task_info.get('filepath')
        
        # Remove file if exists
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        
        # Remove from tasks
        del download_tasks[download_id]
        
        return {"message": "Cleanup completed"}
    
    return {"message": "Download ID not found"}

# Cleanup old downloads periodically
@app.on_event("startup")
async def startup_event():
    """Clean up old downloads on startup"""
    # In a production environment, you might want to implement
    # a more sophisticated cleanup mechanism
    pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
