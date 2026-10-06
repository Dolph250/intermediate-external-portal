// GitHub Pages: unknown paths get 404.html; a copy of index.html lets deep links work.
import { copyFileSync, writeFileSync } from 'node:fs'
copyFileSync('dist/index.html', 'dist/404.html')
writeFileSync('dist/.nojekyll', '')
console.log('dist/404.html and dist/.nojekyll written')
