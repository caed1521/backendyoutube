# 🐳 Despliegue en VPS con EasyPanel - Docker

## 🎯 Ventajas de tu VPS vs opciones gratuitas

✅ **Sin cold starts** - siempre activo 24/7  
✅ **Recursos dedicados** - mejor rendimiento  
✅ **Control total** - sin límites de uso  
✅ **Dominio personalizado** - más profesional  
✅ **FFmpeg incluido** - en el contenedor Docker  

## 📋 Pasos para desplegar en EasyPanel

### 1. Preparar el repositorio

```bash
cd C:\Users\carlo\CascadeProjects\youtube-downloader\backend
git init
git add .
git commit -m "Backend with Docker support for VPS deployment"
git remote add origin https://github.com/TU-USUARIO/youtube-downloader-backend.git
git push -u origin main
```

### 2. Configurar en EasyPanel

1. **Accede a tu EasyPanel**
2. **New Service** → **App**
3. **Source**: GitHub Repository
4. **Repository**: `tu-usuario/youtube-downloader-backend`
5. **Build Method**: Docker
6. **Dockerfile Path**: `./Dockerfile` (detectado automáticamente)

### 3. Configurar variables de entorno

En EasyPanel → Environment Variables:
```
ALLOWED_ORIGINS=https://tu-dominio.com,https://tu-netlify-app.netlify.app
PORT=8000
```

### 4. Configurar dominio

**Opción A: Subdominio**
- En EasyPanel → Domains
- Agregar: `api.tu-dominio.com`

**Opción B: Puerto específico**
- Usar: `tu-dominio.com:8000`

### 5. Deploy!

- EasyPanel construirá automáticamente el contenedor Docker
- Instalará Python, FFmpeg y todas las dependencias
- Iniciará el servicio en el puerto 8000

## 🔧 Archivos Docker creados

- **`Dockerfile`** - Configuración del contenedor optimizada
- **`docker-compose.yml`** - Para despliegue local o manual
- **`.dockerignore`** - Optimiza la construcción del contenedor

## 🌐 Configuración completa

**Frontend**: Netlify → `https://tu-app.netlify.app`  
**Backend**: Tu VPS → `https://api.tu-dominio.com`

## ✅ Verificación

1. **Health check**: `https://api.tu-dominio.com/health`
2. **API funcionando**: `https://api.tu-dominio.com/`
3. **Prueba completa**: Descargar un video desde tu frontend

## 🔄 Actualizaciones automáticas

EasyPanel puede configurarse para:
- **Auto-deploy** desde GitHub (push → deploy automático)
- **Webhooks** para actualizaciones instantáneas

## 🐛 Troubleshooting

**Error de construcción Docker:**
- Verifica que todos los archivos estén en GitHub
- Revisa los logs de construcción en EasyPanel

**Error de CORS:**
- Asegúrate de que `ALLOWED_ORIGINS` incluya tu dominio de Netlify
- Formato: `https://dominio1.com,https://dominio2.com`

**Error de FFmpeg:**
- El Dockerfile instala FFmpeg automáticamente
- Si hay problemas, revisa los logs del contenedor

## 💡 Comandos útiles para desarrollo local

**Construir imagen:**
```bash
docker build -t youtube-downloader-backend .
```

**Ejecutar localmente:**
```bash
docker-compose up -d
```

**Ver logs:**
```bash
docker-compose logs -f
```

**Parar servicio:**
```bash
docker-compose down
```

## 🚀 Próximo paso

Una vez desplegado el backend:
1. Actualiza `config.js` con tu URL real: `https://api.tu-dominio.com`
2. Sube el frontend a Netlify
3. ¡Tu aplicación estará lista para producción! 🎉
