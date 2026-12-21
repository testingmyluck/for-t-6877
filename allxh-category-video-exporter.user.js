// ==UserScript==
// @name         ALLXH Category Video Exporter
// @namespace    allxh-category-video-exporter
// @version      1.0.0
// @description  Export video-card metadata from each ALLXH category /best listing, up to 20 pages.
// @match        https://allxh.live/*
// @match        https://www.allxh.live/*
// @run-at       document-idle
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_deleteValue
// @grant        GM_xmlhttpRequest
// @connect      raw.githubusercontent.com
// ==/UserScript==

(function () {
    'use strict';

    const CATEGORY_JSON_URL =
        'https://raw.githubusercontent.com/testingmyluck/for-t-6877/main/allxh-categories-2026-12-21.json';
    const STATE_KEY = 'allxh_category_video_export_state_v1';
    const MAX_PAGES = 20;
    const PAGE_WAIT_MS = 1800;
    const MAX_SCROLL_STEPS = 24;

    let statusNode, startButton, pauseButton, resetButton;
    let busy = false;
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

    function readState() {
        try {
            const value = GM_getValue(STATE_KEY, '');
            return value ? JSON.parse(value) : null;
        } catch (error) {
            console.error('[ALLXH Exporter] State read failed:', error);
            return null;
        }
    }

    function saveState(state) {
        GM_setValue(STATE_KEY, JSON.stringify(state));
        updatePanel();
    }

    function cleanText(value) {
        return String(value || '').replace(/\s+/g, ' ').trim();
    }

    function absoluteUrl(value) {
        if (!value) return '';
        try {
            const url = new URL(String(value).trim(), location.href);
            return ['http:', 'https:'].includes(url.protocol) ? url.href : '';
        } catch (_) {
            return '';
        }
    }

    function bestCategoryUrl(category) {
        const url = new URL(category.category_url);
        url.pathname = url.pathname.replace(/\/+$/, '') + '/best';
        url.hash = '';
        return url.href;
    }

    function requestJson(url) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'GET',
                url: url,
                timeout: 30000,
                headers: { Accept: 'application/json' },
                onload: response => {
                    if (response.status < 200 || response.status >= 300) {
                        reject(new Error('GitHub category list returned HTTP ' + response.status));
                        return;
                    }
                    try {
                        resolve(JSON.parse(response.responseText));
                    } catch (error) {
                        reject(new Error('Invalid category JSON: ' + error.message));
                    }
                },
                onerror: () => reject(new Error('Could not download category JSON from GitHub.')),
                ontimeout: () => reject(new Error('Timed out downloading category JSON.'))
            });
        });
    }

    function srcsetCandidates(srcset) {
        if (!srcset) return [];
        return String(srcset).split(',').map(item => {
            const parts = item.trim().split(/\s+/);
            const descriptor = parts[1] || '';
            const number = parseFloat(descriptor) || 1;
            return {
                url: absoluteUrl(parts[0]),
                score: number * (descriptor.endsWith('x') ? 1000 : 1)
            };
        }).filter(item => item.url)
          .sort((a, b) => b.score - a.score)
          .map(item => item.url);
    }

    function dataAttributes(element) {
        const output = {};
        if (!element || !element.attributes) return output;
        Array.from(element.attributes).forEach(attr => {
            if (attr.name.startsWith('data-')) output[attr.name] = attr.value;
        });
        return output;
    }

    function cardRoot(anchor) {
        return anchor.closest(
            'article,li,[class*="thumbItem"],[class*="videoItem"],' +
            '[class*="tile"],[class*="videoCard"],[class*="card"]'
        ) || anchor.parentElement?.parentElement || anchor;
    }

    function readDuration(root, text) {
        const selectors = [
            '[class*="duration"]', '[data-duration]', 'time'
        ];
        for (const selector of selectors) {
            const element = root.querySelector(selector);
            if (!element) continue;
            const value = cleanText(
                element.getAttribute('content') ||
                element.getAttribute('datetime') ||
                element.getAttribute('aria-label') ||
                element.getAttribute('title') ||
                element.textContent
            );
            if (value) return value;
        }
        const match = cleanText(text).match(/\b(?:\d{1,2}:)?\d{1,2}:\d{2}\b/);
        return match ? match[0] : '';
    }

    function firstText(root, selectors) {
        for (const selector of selectors) {
            const element = root.querySelector(selector);
            if (!element) continue;
            const value = cleanText(
                element.getAttribute('content') ||
                element.getAttribute('aria-label') ||
                element.getAttribute('title') ||
                element.getAttribute('data-title') ||
                element.textContent
            );
            if (value) return value;
        }
        return '';
    }

    function extractCard(anchor, category, pageNumber) {
        const href = absoluteUrl(anchor.getAttribute('href'));
        if (!href) return null;

        const parsed = new URL(href);
        if (!['allxh.live', 'www.allxh.live'].includes(parsed.hostname)) return null;
        if (/\/categories\/|\/tags?\//i.test(parsed.pathname)) return null;

        const root = cardRoot(anchor);
        const image = root.querySelector('img');
        const video = root.querySelector('video');
        if (!image && !video && !root.querySelector('[style*="background-image"]')) return null;

        const thumbnailCandidates = [];
        if (image) {
            [
                'data-full', 'data-original', 'data-large', 'data-lazy-src',
                'data-src', 'data-image', 'data-url'
            ].forEach(name => thumbnailCandidates.push(absoluteUrl(image.getAttribute(name))));
            thumbnailCandidates.push(...srcsetCandidates(image.getAttribute('data-srcset')));
            thumbnailCandidates.push(...srcsetCandidates(image.getAttribute('srcset')));
            thumbnailCandidates.push(absoluteUrl(image.currentSrc));
            thumbnailCandidates.push(absoluteUrl(image.getAttribute('src')));
        }

        const background = root.querySelector('[style*="background-image"]');
        if (background) {
            const css = getComputedStyle(background).backgroundImage || '';
            const match = css.match(/url\((?:"([^"]+)"|'([^']+)'|(.+?))\)/i);
            if (match) thumbnailCandidates.push(absoluteUrl(match[1] || match[2] || match[3]));
        }

        const thumbnails = [...new Set(thumbnailCandidates.filter(Boolean))];

        const previewCandidates = [];
        if (video) {
            [
                video.currentSrc,
                video.getAttribute('src'),
                video.getAttribute('data-src'),
                video.getAttribute('data-preview'),
                video.getAttribute('data-preview-src')
            ].forEach(value => previewCandidates.push(absoluteUrl(value)));
        }
        const sources = Array.from(root.querySelectorAll('video source,source'));
        sources.forEach(source => previewCandidates.push(absoluteUrl(source.getAttribute('src'))));

        [root, anchor, image, video].filter(Boolean).forEach(element => {
            const attrs = dataAttributes(element);
            Object.entries(attrs).forEach(([name, value]) => {
                if (/preview|trailer|video|clip|source/i.test(name)) {
                    const candidate = absoluteUrl(value);
                    if (candidate) previewCandidates.push(candidate);
                }
            });
        });

        const cardText = cleanText(root.innerText || root.textContent);
        const title = firstText(root, [
            'h2', 'h3', 'h4', '[class*="title"]',
            '[class*="header"]', '[data-title]', '[title]'
        ]) || cleanText(
            anchor.getAttribute('title') ||
            anchor.getAttribute('aria-label') ||
            (image && image.getAttribute('alt')) ||
            ''
        );

        const tags = Array.from(root.querySelectorAll(
            'a[href*="/tags/"],a[href*="/tag/"],a[href*="/categories/"]'
        )).map(link => ({
            name: cleanText(link.innerText || link.textContent || link.title),
            url: absoluteUrl(link.getAttribute('href'))
        })).filter(item => item.name && item.url && item.url !== category.category_url);

        const creators = Array.from(root.querySelectorAll(
            'a[href*="/models/"],a[href*="/model/"],a[href*="/users/"],' +
            'a[href*="/user/"],a[href*="/channels/"],a[href*="/pornstars/"]'
        )).map(link => ({
            name: cleanText(link.innerText || link.textContent),
            url: absoluteUrl(link.getAttribute('href'))
        })).filter(item => item.name && item.url);

        const views = (cardText.match(/\b[\d,.]+\s*(?:views?|watching)\b/i) || [])[0] || '';
        const likes = (cardText.match(/\b[\d,.]+\s*(?:likes?|votes?)\b/i) || [])[0] || '';
        const id = root.getAttribute('data-video-id') ||
            root.getAttribute('data-id') ||
            anchor.getAttribute('data-id') ||
            parsed.pathname.split('/').filter(Boolean).pop() || href;

        return {
            video_id: String(id),
            title: title,
            video_url: href,
            thumbnail_url: thumbnails[0] || '',
            thumbnail_candidates: thumbnails,
            preview_urls: [...new Set(previewCandidates.filter(Boolean))],
            duration: readDuration(root, cardText),
            views: views,
            likes: likes,
            tags: tags,
            creators: creators,
            image_alt: image ? image.getAttribute('alt') || '' : '',
            image_title: image ? image.getAttribute('title') || '' : '',
            image_srcset: image ? image.getAttribute('srcset') || '' : '',
            image_data: dataAttributes(image),
            video_data: dataAttributes(video),
            card_data: dataAttributes(root),
            card_class: String(root.className || ''),
            card_text: cardText.slice(0, 1500),
            category_slug: category.slug,
            category_name: category.name,
            page_number: pageNumber,
            page_url: location.href,
            extracted_at: new Date().toISOString()
        };
    }

    function candidateAnchors() {
        return Array.from(document.querySelectorAll('a[href]')).filter(anchor => {
            const href = absoluteUrl(anchor.getAttribute('href'));
            if (!href) return false;
            const parsed = new URL(href);
            if (!['allxh.live', 'www.allxh.live'].includes(parsed.hostname)) return false;
            if (/\/categories\/|\/tags?\//i.test(parsed.pathname)) return false;
            const root = cardRoot(anchor);
            return Boolean(root && root.querySelector('img,video,[style*="background-image"]'));
        });
    }

    async function scrollPage() {
        let previousHeight = 0;
        let previousCount = 0;
        let stable = 0;

        for (let i = 0; i < MAX_SCROLL_STEPS; i++) {
            const height = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            const count = document.querySelectorAll('a[href]').length;
            window.scrollTo(0, height);
            await sleep(450);
            const newHeight = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            const newCount = document.querySelectorAll('a[href]').length;

            if (newHeight === previousHeight && newCount === previousCount) stable++;
            else stable = 0;

            previousHeight = newHeight;
            previousCount = newCount;
            if (stable >= 3) break;
        }

        window.scrollTo(0, 0);
        await sleep(250);
    }

    function extractPage(category, pageNumber) {
        const output = [];
        const seen = new Set();

        candidateAnchors().forEach(anchor => {
            const record = extractCard(anchor, category, pageNumber);
            if (!record) return;
            const key = record.video_url || record.video_id;
            if (seen.has(key)) return;
            seen.add(key);
            output.push(record);
        });

        return output;
    }

    function nextPageUrl(pageNumber) {
        const links = Array.from(document.querySelectorAll('a[href]'));

        const rel = links.find(link =>
            (link.getAttribute('rel') || '').toLowerCase().split(/\s+/).includes('next')
        );
        if (rel) {
            const candidate = absoluteUrl(rel.getAttribute('href'));
            if (candidate && new URL(candidate).hostname === location.hostname) return candidate;
        }

        const next = links.find(link => {
            const label = [
                link.innerText, link.getAttribute('aria-label'),
                link.getAttribute('title'), link.className
            ].join(' ').toLowerCase();
            return /\bnext\b|pagination-next|next-page/.test(label) ||
                /^(›|»|→|❯|❯❯)$/.test(cleanText(link.innerText));
        });
        if (next) {
            const candidate = absoluteUrl(next.getAttribute('href'));
            if (candidate && new URL(candidate).hostname === location.hostname) return candidate;
        }

        const numbered = links.map(link => ({
            href: absoluteUrl(link.getAttribute('href')),
            number: parseInt(cleanText(link.innerText), 10)
        })).filter(item => item.href && Number.isInteger(item.number) && item.number > pageNumber)
          .sort((a, b) => a.number - b.number);

        if (numbered.length && new URL(numbered[0].href).hostname === location.hostname) return numbered[0].href;
        return '';
    }

    function loginPromptVisible() {
        const text = cleanText(document.body && document.body.innerText).toLowerCase();
        return (text.includes('join xhamster') || text.includes('sign up')) &&
            (text.includes('log in') || text.includes('verification process'));
    }

    function downloadJson(filename, data) {
        const blob = new Blob([JSON.stringify(data, null, 2)], {
            type: 'application/json;charset=utf-8'
        });
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        link.style.display = 'none';
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
    }

    function updatePanel(message) {
        if (!statusNode) return;
        const state = readState();

        if (message) statusNode.textContent = message;
        else if (!state) statusNode.textContent = 'Ready. Category list loads from your GitHub repository.';
        else if (state.complete) statusNode.textContent =
            'Finished: ' + state.completedCategories.length + ' category JSON files exported.';
        else if (state.paused) statusNode.textContent =
            'Paused at category ' + (state.categoryIndex + 1) + '/' + state.categories.length + '.';
        else if (state.active) {
            const category = state.categories[state.categoryIndex];
            statusNode.textContent = category
                ? category.name + ' | Category ' + (state.categoryIndex + 1) +
                  '/' + state.categories.length + ' | Page ' + state.pageNumber + '/' + MAX_PAGES
                : 'Preparing next category...';
        } else statusNode.textContent = 'Saved progress found. Press Start/Resume.';

        if (startButton) {
            startButton.disabled = busy || Boolean(state && state.active);
            startButton.textContent = state && state.complete ? 'Start new crawl' : 'Start / Resume';
        }
        if (pauseButton) pauseButton.disabled = !state || (!state.active && !state.paused);
        if (resetButton) resetButton.disabled = busy;
    }

    function buildPanel() {
        const host = document.createElement('div');
        host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;';
        const shadow = host.attachShadow({ mode: 'open' });

        shadow.innerHTML =
            '<style>' +
            '*{box-sizing:border-box}.panel{width:290px;padding:15px;border-radius:12px;' +
            'color:#fff;background:#171717;border:1px solid #444;box-shadow:0 6px 30px #0009;' +
            'font:13px Arial,sans-serif}.title{font-size:15px;font-weight:700;margin-bottom:9px}' +
            '.status{color:#ccc;line-height:1.45;margin-bottom:10px}' +
            'button{width:100%;margin-top:7px;padding:9px;border:0;border-radius:6px;' +
            'background:#383838;color:#fff;cursor:pointer;font-weight:700}' +
            'button.primary{background:#2563eb}button:disabled{opacity:.45;cursor:not-allowed}' +
            '.note{color:#aaa;font-size:11px;line-height:1.4;margin-top:10px}</style>' +
            '<div class="panel"><div class="title">ALLXH Category Exporter</div>' +
            '<div class="status">Loading...</div>' +
            '<button class="primary start">Start / Resume</button>' +
            '<button class="pause">Pause</button>' +
            '<button class="reset">Reset saved progress</button>' +
            '<div class="note">Visits each category /best listing, up to 20 pages. ' +
            'Exports one JSON file per category.</div></div>';

        document.body.appendChild(host);
        statusNode = shadow.querySelector('.status');
        startButton = shadow.querySelector('.start');
        pauseButton = shadow.querySelector('.pause');
        resetButton = shadow.querySelector('.reset');

        startButton.addEventListener('click', startCrawl);
        pauseButton.addEventListener('click', pauseCrawl);
        resetButton.addEventListener('click', resetCrawl);
        updatePanel();
    }

    async function startCrawl() {
        if (busy) return;
        busy = true;
        updatePanel('Loading category list from GitHub...');

        try {
            let state = readState();

            if (state && !state.complete) {
                state.active = true;
                state.paused = false;
                saveState(state);
                await continueCrawl();
                return;
            }

            const response = await requestJson(CATEGORY_JSON_URL);
            const categories = Array.isArray(response) ? response : (response.categories || []);
            if (!categories.length) throw new Error('No categories array in the exported JSON.');

            const ready = categories.map(category => ({
                name: category.name || category.slug || '',
                slug: category.slug || '',
                category_url: category.category_url || '',
                best_url: bestCategoryUrl(category)
            })).filter(category => category.slug && category.category_url);

            state = {
                active: true,
                paused: false,
                complete: false,
                categories: ready,
                categoryIndex: 0,
                pageNumber: 1,
                currentPageUrl: '',
                currentVideos: [],
                completedCategories: [],
                startedAt: new Date().toISOString()
            };

            saveState(state);
            await continueCrawl();

        } catch (error) {
            console.error('[ALLXH Exporter]', error);
            updatePanel('Error: ' + error.message);
        } finally {
            busy = false;
            updatePanel();
        }
    }

    function pauseCrawl() {
        const state = readState();
        if (!state) return;
        state.active = false;
        state.paused = true;
        saveState(state);
        updatePanel('Paused. Current category and page progress are saved.');
    }

    function resetCrawl() {
        if (!confirm('Delete saved crawl progress and start from the first category?')) return;
        GM_deleteValue(STATE_KEY);
        updatePanel('Saved progress reset.');
    }

    async function navigateToCurrent(state) {
        const category = state.categories[state.categoryIndex];
        if (!category) return;
        const target = state.currentPageUrl || category.best_url;
        if (location.href !== target) {
            location.href = target;
            return;
        }
        await processCurrentPage();
    }

    async function continueCrawl() {
        const state = readState();
        if (!state || !state.active) return;
        const category = state.categories[state.categoryIndex];
        if (!category) return;

        const expected = state.currentPageUrl || category.best_url;
        const expectedUrl = new URL(expected);
        if (expectedUrl.pathname !== location.pathname || expectedUrl.search !== location.search) {
            location.href = expected;
            return;
        }

        await processCurrentPage();
    }

    async function finishCategory(state, category) {
        const videos = state.currentVideos || [];
        const output = {
            site: 'https://allxh.live',
            category: {
                name: category.name,
                slug: category.slug,
                category_url: category.category_url,
                best_url: category.best_url
            },
            extracted_at: new Date().toISOString(),
            pages_scraped: state.pageNumber,
            max_pages: MAX_PAGES,
            total_videos: videos.length,
            videos: videos
        };

        downloadJson('allxh-videos-' + category.slug + '.json', output);

        state.completedCategories.push({
            name: category.name,
            slug: category.slug,
            pages_scraped: output.pages_scraped,
            total_videos: videos.length,
            exported_at: output.extracted_at
        });

        state.categoryIndex++;
        state.pageNumber = 1;
        state.currentPageUrl = '';
        state.currentVideos = [];

        if (state.categoryIndex >= state.categories.length) {
            state.active = false;
            state.paused = false;
            state.complete = true;

            const summary = {
                site: 'https://allxh.live',
                started_at: state.startedAt,
                finished_at: new Date().toISOString(),
                total_categories: state.categories.length,
                completed_categories: state.completedCategories.length,
                total_videos: state.completedCategories.reduce(
                    (sum, item) => sum + item.total_videos, 0
                ),
                categories: state.completedCategories
            };
            saveState(state);
            downloadJson('allxh-category-video-summary.json', summary);
            updatePanel('All categories finished. JSON exports downloaded.');
            return;
        }

        saveState(state);
        await sleep(1800);
        await navigateToCurrent(state);
    }

    async function processCurrentPage() {
        if (document.documentElement.dataset.allxhProcessing === '1') return;
        document.documentElement.dataset.allxhProcessing = '1';

        try {
            let state = readState();
            if (!state || !state.active) return;

            if (loginPromptVisible()) {
                state.active = false;
                state.paused = true;
                saveState(state);
                updatePanel('A site login/signup prompt is visible. Complete normal site access, then press Start/Resume. This script does not dismiss access gates.');
                return;
            }

            const category = state.categories[state.categoryIndex];
            if (!category) return;

            await sleep(PAGE_WAIT_MS);
            await scrollPage();

            state = readState();
            if (!state || !state.active) return;

            const pageVideos = extractPage(category, state.pageNumber);
            const existing = new Set((state.currentVideos || []).map(item => item.video_url));
            let added = 0;

            pageVideos.forEach(record => {
                if (!existing.has(record.video_url)) {
                    state.currentVideos.push(record);
                    existing.add(record.video_url);
                    added++;
                }
            });

            saveState(state);
            updatePanel(category.name + ': page ' + state.pageNumber +
                ', ' + state.currentVideos.length + ' unique videos');

            if (state.pageNumber >= MAX_PAGES ||
                (state.pageNumber > 1 && added === 0)) {
                await finishCategory(state, category);
                return;
            }

            let next = nextPageUrl(state.pageNumber);
            if (!next) {
                const fallback = new URL(location.href);
                fallback.searchParams.set('page', String(state.pageNumber + 1));
                next = fallback.href;
            }

            if (next === location.href) {
                await finishCategory(state, category);
                return;
            }

            state.pageNumber++;
            state.currentPageUrl = next;
            saveState(state);
            await sleep(700);
            location.href = next;

        } catch (error) {
            console.error('[ALLXH Exporter] Extraction error:', error);
            updatePanel('Page error: ' + error.message + '. Progress saved; press Start/Resume to retry.');
        } finally {
            document.documentElement.dataset.allxhProcessing = '0';
        }
    }

    buildPanel();

    const saved = readState();
    if (saved && saved.active) {
        setTimeout(() => {
            if (busy) return;
            busy = true;
            continueCrawl().finally(() => {
                busy = false;
                updatePanel();
            });
        }, 1000);
    }
})();