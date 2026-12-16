# Cuentas BAST AI — Google + Supabase (guía de configuración)

Estado: la app sigue funcionando **sin cuentas** (modo local, como hoy).
Esto activa el login opcional y la sincronización de chats entre dispositivos.
La clave de NVIDIA **nunca** se sube a la nube: sigue solo en tu dispositivo.

## 1. Crear el proyecto en Supabase (2 min)

1. Entra a <https://supabase.com> → *Start your project* → crea un proyecto
   (región: la más cercana, p. ej. São Paulo; tiene plan gratis).
2. En el panel: **SQL Editor → New query**, pega todo el contenido de
   `supabase/schema.sql` y pulsa **Run**. (Crea la tabla `chats` con RLS:
   cada usuario solo ve los suyos.)
3. Anota de **Settings → API**:
   - `Project URL` (ej. `https://abcdxyz.supabase.co`)
   - `anon public` key (la pública, NO la `service_role`).

## 2. Crear el cliente OAuth en Google Cloud (5 min)

1. Entra a <https://console.cloud.google.com/apis/credentials>.
2. Crea un proyecto (o usa el tuyo) → **Credentials → Create credentials →
   OAuth client ID → Web application**.
3. En *Authorized redirect URIs* agrega exactamente:
   `https://<TU_PROJECT_REF>.supabase.co/auth/v1/callback`
   (sin la `https://` inicial del ref, va el dominio completo de tu proyecto Supabase).
4. Copia el **Client ID** y el **Client secret**.

## 3. Conectar Google en Supabase (2 min)

1. **Authentication → Sign In / Providers → Google**: activa el proveedor
   y pega el Client ID y Client Secret.
2. **Authentication → URL Configuration**:
   - *Site URL*: `https://ai.yeremisb.com`
   - *Redirect URLs*: agrega
     - `https://ai.yeremisb.com/auth-callback.html`
     - `http://localhost:8000/auth-callback.html` (para pruebas locales)

## 4. Publicar la página de callback

Copia `supabase/auth-callback.html` a la raíz del repo de Pages
(`BAST-AI`) y haz push. Queda en `https://ai.yeremisb.com/auth-callback.html`.
Esa página recibe el token de Google/Supabase y lo guarda donde la app
lo lee al arrancar (mismo `localStorage` que usa la persistencia actual).

## 5. Cableado en la app (lo hago yo, con tus datos)

Pásame por este chat:
- `SUPABASE_URL` (el Project URL)
- `SUPABASE_ANON_KEY` (la pública)

Con eso implemento en `main.py`:
- Botón **"Iniciar sesión con Google"** en Configuración.
- Lectura de sesión guardada al arrancar; si existe, la app entra con tu cuenta.
- **Sincronización**: al iniciar sesión sube tus chats locales y baja los de
  la nube (gana el más reciente por `fecha_actualizacion`). Sin sesión, todo
  sigue local como hoy.
- En escritorio el login abre el navegador y la página de callback te muestra
  un código para pegar en la app (queda para una segunda fase hacerlo automático).

## Notas

- Google maneja contraseñas; nosotros nunca las vemos.
- La clave `anon` es pública por diseño: lo que la protege es RLS (ya puesto en el SQL).
- No compartir jamás la clave `service_role`.
