// Compensation display uses the configured currency, limits and conversion factors.
import {readFileSync} from 'node:fs';
const defaults=JSON.parse(readFileSync(new URL('./defaults.json',import.meta.url),'utf8')).pay;
const config=value=>({...defaults,...value});
const escape=value=>String(value).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
export function normalizePay(text, options) {
  const policy=config(options),currency=escape(policy.currency),symbol=escape(policy.symbol);
  if(typeof text!=='string' || new RegExp(policy.excluded_pattern,'i').test(text))return null;
  const unitPattern=policy.unit_pattern;
  const money='(?:'+symbol+'|'+currency+'\\s*)?\\d[\\d,]*(?:\\.\\d+)?\\s*[kK]?';
  const stated=text.replace(new RegExp('(\\d[\\d,]*(?:\\.\\d+)?\\s*k?)\\s+'+currency+'\\b','gi'),(_,amount)=>policy.currency+' '+amount);
  const rx=new RegExp('(?:'+symbol+'|'+currency+'\\s*)('+money+')(?:\\s*(?:-|–|—|to)\\s*('+money+'))?\\s*(?:'+currency+'\\s*)?(?:/\\s*|per\\s+|an?\\s+)?\\s*(?:'+unitPattern+'\\b)?','gi');
  const figures = [];
  const number = s => Number(s.replace(/[^\d.]/g, '')) * (/k/i.test(s) ? 1000 : 1);
  for (const match of stated.matchAll(rx)) {
    let low = number(match[1]), high = match[2] ? number(match[2]) : low;
    if (match[2] && /k/i.test(match[2]) && !/k/i.test(match[1]) && low < 1000) low *= 1000;
    const word = (match[3] || '').toLowerCase();
    const unit = /^h/.test(word) ? 'hour' : /^w/.test(word) ? 'week' : /^m/.test(word) ? 'month' : word ? 'year'
      : /\bhourly\b/i.test(text) ? 'hour' : /\bweekly\b/i.test(text) ? 'week' : /\bmonthly\b/i.test(text) ? 'month'
      : /annual|salary/i.test(text) && low >= policy.year_minimum ? 'year' : null;
    if (unit) figures.push({low, high, unit});
  }
  if (!figures.length) return null;
  const unit = figures[0].unit, same = figures.filter(f => f.unit === unit);
  const low = Math.min(...same.map(f=>f.low)), high = Math.max(...same.map(f=>f.high));
  const limits = policy.limits;
  if (low < limits[unit][0] || high > limits[unit][1]) return null;
  const annual = policy.annual_factors[unit];
  return {hourly:[Math.round(low*annual/policy.hours_per_year),Math.round(high*annual/policy.hours_per_year)],
    yearly:[Math.round(low*annual/1000)*1000,Math.round(high*annual/1000)*1000], unit, currency:policy.currency,
    basis:['hour','year'].includes(unit) ? 'stated' : 'converted'};
}

export function extractPay(description, options) {
  const policy=config(options);
  if (typeof description !== 'string') return null;
  const lines=description.split(/\n|(?<=[.!?])\s+/).filter(line=>new RegExp(policy.extract_pattern,'i').test(line) && new RegExp(policy.context_pattern,'i').test(line));
  return lines.length ? lines.join(' ').trim() : null;
}

export function payFields(posting, options) {
  const pay = posting.pay || extractPay(posting.description, options);
  return {pay:pay || null, pay_normalized:normalizePay(pay, options)};
}
