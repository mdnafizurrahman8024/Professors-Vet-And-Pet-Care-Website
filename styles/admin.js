// Colours and type of the clinic admin. After a change run: python styles/build.py
module.exports = {
    // Written in the pages with a number that is filled in later.
    safelist: [{pattern: /^(bg|text)-(emerald|sky|orange|teal|indigo|rose|cyan|slate)-(100|950)$/, variants: ['dark']},
        {pattern: /^bg-(emerald|sky|orange|teal|indigo|rose)-700$|^bg-cyan-800$|^bg-slate-700$/}, {pattern: /^(grid-cols|col-span)-[1-6]$/, variants: ['sm', 'md']}],
    content: ['./templates/**/*.html', './static/**/*.js', './accounts/*.py', './core/templatetags/*.py', './manage_panel/**/*.py'],
    darkMode: 'media', theme: {extend: {
            colors: {brand: {50: '#ecfdf5', 100: '#d1fae5', 200: '#a7f3d0', 400: '#34d399', 500: '#10b981', 600: '#047857', 700: '#065f46', 800: '#064e3b'}},
            fontFamily: {sans: ['Plus Jakarta Sans', 'Hind Siliguri', 'system-ui', 'sans-serif']}}}};
