#!/usr/bin/env node
/**
 * Kanasta Caravan Park — Availability Checker
 * Uses Playwright to query the RMS IBE and return available rooms as JSON.
 *
 * Usage:
 *   node check_availability.js --checkin 2026-05-02 --checkout 2026-05-04 --adults 2
 *
 * Output: JSON array of available rooms to stdout, errors to stderr.
 */

const { chromium } = require('/home/admin01/ratechecker/node_modules/playwright');

const args = process.argv.slice(2);
const get = (flag) => { const i = args.indexOf(flag); return i >= 0 ? args[i + 1] : null; };

const checkin  = get('--checkin');
const checkout = get('--checkout');
const adults   = parseInt(get('--adults') || '2', 10);

if (!checkin || !checkout) {
  console.error('Usage: node check_availability.js --checkin YYYY-MM-DD --checkout YYYY-MM-DD [--adults N]');
  process.exit(1);
}

function monthsApart(fromDate, toDate) {
  return (toDate.getFullYear() - fromDate.getFullYear()) * 12 + (toDate.getMonth() - fromDate.getMonth());
}

function dayOfMonth(dateStr) {
  return String(parseInt(dateStr.split('-')[2], 10));
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();

  let availBody = null;
  page.on('response', async res => {
    if (res.url().includes('GetCatAvail') || res.url().includes('GetAreaAvail')) {
      try {
        const text = await res.text();
        if (!availBody || text.length > availBody.length) availBody = text;
      } catch (e) {}
    }
  });

  try {
    await page.goto('https://ibe12.rmscloud.com/6E850772B1FB7D66/1', {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    });
    await page.waitForTimeout(4000);

    // Open date picker
    await page.click('text=Check In');
    await page.waitForTimeout(1500);

    // Helper: click a day in the calendar by day-of-month string
    const clickDay = async (dayStr) => {
      await page.evaluate((day) => {
        const cells = Array.from(document.querySelectorAll('.mbsc-calendar-cell'));
        const avail = cells.filter(c => !c.classList.contains('mbsc-disabled'));
        const target = avail.find(c => c.querySelector('.mbsc-calendar-day-text')?.innerText.trim() === day);
        if (target) target.click();
        else throw new Error(`Day ${day} not found in calendar`);
      }, dayStr);
      await page.waitForTimeout(600);
    };

    // Calendar shows current month + next month side by side.
    // We only need to advance if check-in is 2+ months away.
    const today = new Date();
    today.setDate(1);
    const checkinDate = new Date(checkin + 'T00:00:00');
    checkinDate.setDate(1);
    const monthsToAdvance = Math.max(0, monthsApart(today, checkinDate) - 1);

    for (let i = 0; i < monthsToAdvance; i++) {
      await page.click('[aria-label="Next page"]');
      await page.waitForTimeout(400);
    }

    // Select check-in day
    await clickDay(dayOfMonth(checkin));

    // After check-in, calendar shows [checkin month] and [checkin month+1].
    // Advance further only if checkout is 2+ months beyond check-in month.
    const checkoutDate = new Date(checkout + 'T00:00:00');
    checkoutDate.setDate(1);
    const extraMonths = Math.max(0, monthsApart(checkinDate, checkoutDate) - 1);
    for (let i = 0; i < extraMonths; i++) {
      await page.click('[aria-label="Next page"]');
      await page.waitForTimeout(400);
    }

    // Select check-out day
    await clickDay(dayOfMonth(checkout));

    // Set guest count if not default (default is 1, but field shows "1 Guest")
    if (adults !== 2) {
      // The guest field is a MUI input — click and adjust
      const guestInput = await page.$('input[value*="Guest"]');
      if (guestInput) {
        await guestInput.click();
        await page.waitForTimeout(500);
        // Look for + button and click it (adults - default)
        const plusBtns = await page.$$('button[aria-label="Increment"], button:has-text("+")');
        const clicks = adults - 2;
        for (let i = 0; i < Math.abs(clicks); i++) {
          if (clicks > 0 && plusBtns[0]) await plusBtns[0].click();
          await page.waitForTimeout(200);
        }
      }
    }

    // Click Search
    await page.click('button:has-text("Search")');
    await page.waitForTimeout(8000);

    if (!availBody) {
      console.error('No availability response captured from IBE');
      await browser.close();
      process.exit(1);
    }

    const data = JSON.parse(availBody);
    const rows = data.categoryRows || [];
    const nights = Math.round((new Date(checkout) - new Date(checkin)) / 86400000);

    const results = rows
      .filter(cat => cat.anyAvailRates)
      .map(cat => {
        // Find the cheapest available rack/direct tariff
        const tariffs = (cat.tariffs || []).filter(t => t.bookingAllowed && !t.isSoldOut && !t.isMlosCheckFailed);
        const cheapest = tariffs.sort((a, b) => parseFloat(a.bookingTariff) - parseFloat(b.bookingTariff))[0];
        return {
          name: cat.categoryName,
          maxOccupancy: cat.maxOccupancy,
          totalPrice: cheapest ? parseFloat(cheapest.bookingTariff) : parseFloat(cat.ratesFrom),
          nightlyRate: cheapest ? parseFloat(cheapest.averageNightlyTariff) : null,
          rateName: cheapest ? cheapest.tariffName : null,
          nights,
          checkin,
          checkout,
        };
      })
      .filter(r => r.totalPrice > 0)
      .sort((a, b) => a.totalPrice - b.totalPrice);

    console.log(JSON.stringify(results, null, 2));

  } catch (err) {
    console.error('Error:', err.message);
    await browser.close();
    process.exit(1);
  }

  await browser.close();
})();
