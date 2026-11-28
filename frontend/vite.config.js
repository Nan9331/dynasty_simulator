import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        // SSE 支持：禁用代理缓冲，确保流式事件实时传递
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes, req, res) => {
            // 对 SSE 响应禁用缓冲
            if (proxyRes.headers['content-type']?.includes('text/event-stream')) {
              // 关闭 Node.js 层面的响应缓冲
              res.flushHeaders();
            }
          });
        },
      },
    },
  },
  build: {
    // 确保所有输出文件名包含内容 hash，防止浏览器缓存旧版本
    rollupOptions: {
      output: {
        entryFileNames: 'assets/[name]-[hash].js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash].[ext]',
      },
    },
  },
})
