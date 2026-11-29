import { defineConfig } from 'vite';

export default defineConfig({ server: { proxy: { '/api': process.env.E2E_API_PROXY || 'http://127.0.0.1:8000' } } });
