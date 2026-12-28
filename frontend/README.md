# React 前端

前端通过 `/api/v1/abagent` 访问 FastAPI。Vite 默认将请求代理到 `http://127.0.0.1:8000`。如需指定其他后端地址，启动 Vite 时设置 `AB_BACKEND_ORIGIN`。

在项目根目录用 `./start.sh` 一起启动前后端，或用 `./start.sh frontend` 单独启动前端。在本目录运行 `npm test` 可检查界面行为，运行 `npm run build` 可构建前端。模型配置由后端读取。
