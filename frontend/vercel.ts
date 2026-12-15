import type { VercelConfig } from '@vercel/config/v1'

// Keep HttpOnly cookies and EventSource on the frontend origin.
const upstream = process.env.VITE_API_URL?.replace(/\/+$/, '')

const config: VercelConfig = upstream
  ? {
      buildCommand: 'VITE_API_URL= npm run build',
      rewrites: [{ source: '/api/:path*', destination: `${upstream}/api/:path*` }],
    }
  : {}

export default config
