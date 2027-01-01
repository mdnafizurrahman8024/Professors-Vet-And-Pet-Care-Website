// Colours and type of the public pages. After a change run: python styles/build.py
module.exports = {
    // Written in the pages with a number that is filled in later.
    safelist: [{pattern: /^(grid-cols|col-span)-[1-6]$/, variants: ['sm', 'md']}],
    content: ['./templates/**/*.html', './static/**/*.js', './accounts/*.py', './core/templatetags/*.py', './manage_panel/**/*.py'],
    darkMode: 'class',
    theme: {
        extend: {
            colors: {
                brand: {
                    50: '#ecfdf5',
                    100: '#d1fae5',
                    200: '#a7f3d0',
                    300: '#6ee7b7',
                    400: '#34d399',
                    500: '#10b981', // Emerald primary
                    600: '#059669',
                    700: '#047857',
                    800: '#065f46',
                    900: '#064e3b',
                    950: '#022c22',
                },
                accent: {
                    50: '#eff6ff',
                    100: '#dbeafe',
                    200: '#bfdbfe',
                    400: '#60a5fa',
                    500: '#3b82f6',
                    600: '#2563eb',
                    700: '#1d4ed8',
                },
                amberbrand: {
                    400: '#fbbf24',
                    500: '#f59e0b',
                    600: '#d97706',
                }
            },
            fontFamily: {
                sans: ['Plus Jakarta Sans', 'Hind Siliguri', 'system-ui', 'sans-serif'],
            },
            animation: { 'marquee': 'marquee 25s linear infinite' },
            keyframes: {
                marquee: {
                    '0%': { transform: 'translateX(0%)' },
                    '100%': { transform: 'translateX(-50%)' },
                }
            }
        }
    }
};
