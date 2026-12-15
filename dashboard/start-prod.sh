#!/bin/sh
PATH="/Users/charlesniu/.local/bin:/Users/charlesniu/.hermes/node/bin:$PATH"
NODE_ENV="production"
VITE_BACKEND_ORIGIN="http://127.0.0.1:41000"
VITE_PAPER_BACKEND_ORIGIN="http://127.0.0.1:41010"
export NODE_ENV VITE_BACKEND_ORIGIN VITE_PAPER_BACKEND_ORIGIN
exec npm run preview -- --host 127.0.0.1 --port 5173
