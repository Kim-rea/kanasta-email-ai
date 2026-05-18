'use strict';

const fs = require('fs');
const path = require('path');
const { execFile, spawn } = require('child_process');

const SDK_CJS = '/home/admin01/.local/lib/node_modules/@modelcontextprotocol/sdk/dist/cjs';
const ZOD_PATH = '/home/admin01/.local/lib/node_modules/@modelcontextprotocol/sdk/node_modules/zod';

const { McpServer } = require(SDK_CJS + '/server/mcp.js');
const { StdioServerTransport } = require(SDK_CJS + '/server/stdio.js');
const z = require(ZOD_PATH);

const DRAFTS_DIR = '/home/admin01/kanasta-email-ai/drafts';
const FEEDBACK_FILE = '/home/admin01/kanasta-email-ai/pending_feedback.json';
const ENV_FILE = '/home/admin01/kanasta-email-ai/.env';

// Helper: return a text content result
function textResult(text) {
  return { content: [{ type: 'text', text: String(text) }] };
}

// Helper: parse .env file into an object
function loadEnvFile(filePath) {
  try {
    const lines = fs.readFileSync(filePath, 'utf8').split('\n');
    const env = {};
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith('#')) continue;
      const eqIdx = trimmed.indexOf('=');
      if (eqIdx === -1) continue;
      let key = trimmed.slice(0, eqIdx).trim();
      let val = trimmed.slice(eqIdx + 1).trim();
      // Strip surrounding quotes
      if ((val.startsWith("'") && val.endsWith("'")) ||
          (val.startsWith('"') && val.endsWith('"'))) {
        val = val.slice(1, -1);
      }
      env[key] = val;
    }
    return env;
  } catch (e) {
    return {};
  }
}

const server = new McpServer(
  { name: 'kanasta-email-ai', version: '1.0.0' },
  { capabilities: { tools: {} } }
);

// 1. list_drafts
server.tool(
  'list_drafts',
  'List all draft files in the kanasta-email-ai drafts directory',
  {},
  async () => {
    try {
      const files = fs.readdirSync(DRAFTS_DIR);
      return textResult(JSON.stringify(files, null, 2));
    } catch (e) {
      return textResult('Error listing drafts: ' + e.message);
    }
  }
);

// 2. read_draft
server.tool(
  'read_draft',
  'Read the content of a specific draft file by filename',
  { filename: z.string().describe('The filename of the draft to read') },
  async ({ filename }) => {
    try {
      // Safety: prevent path traversal
      const safe = path.basename(filename);
      const filePath = path.join(DRAFTS_DIR, safe);
      const content = fs.readFileSync(filePath, 'utf8');
      return textResult(content);
    } catch (e) {
      return textResult('Error reading draft "' + filename + '": ' + e.message);
    }
  }
);

// 3. get_pending_feedback
server.tool(
  'get_pending_feedback',
  'Read pending_feedback.json and return the first 10 entries',
  {},
  async () => {
    try {
      const raw = fs.readFileSync(FEEDBACK_FILE, 'utf8');
      const parsed = JSON.parse(raw);
      const entries = Array.isArray(parsed) ? parsed.slice(0, 10) : parsed;
      return textResult(JSON.stringify(entries, null, 2));
    } catch (e) {
      return textResult('Error reading pending feedback: ' + e.message);
    }
  }
);

// 4. run_email_check
server.tool(
  'run_email_check',
  'Run email_ai.py to process incoming emails (30s timeout). Loads KANASTA_EMAIL_PASS from .env',
  {},
  async () => {
    return new Promise((resolve) => {
      const envVars = loadEnvFile(ENV_FILE);
      const childEnv = Object.assign({}, process.env, envVars);

      const child = spawn('python3', ['/home/admin01/kanasta-email-ai/email_ai.py'], {
        env: childEnv,
        timeout: 30000,
      });

      let stdout = '';
      let stderr = '';

      child.stdout.on('data', (d) => { stdout += d.toString(); });
      child.stderr.on('data', (d) => { stderr += d.toString(); });

      child.on('close', (code, signal) => {
        const result = [
          'Exit code: ' + (code !== null ? code : 'null') + (signal ? ' (signal: ' + signal + ')' : ''),
          '--- stdout ---',
          stdout || '(empty)',
          '--- stderr ---',
          stderr || '(empty)',
        ].join('\n');
        resolve(textResult(result));
      });

      child.on('error', (e) => {
        resolve(textResult('Error spawning email_ai.py: ' + e.message));
      });
    });
  }
);

// 5. check_availability
server.tool(
  'check_availability',
  'Check property availability for given dates and number of adults',
  {
    checkin: z.string().describe('Check-in date (YYYY-MM-DD)'),
    checkout: z.string().describe('Check-out date (YYYY-MM-DD)'),
    adults: z.number().int().positive().optional().describe('Number of adults (default 2)'),
  },
  async ({ checkin, checkout, adults }) => {
    return new Promise((resolve) => {
      const args = [
        '/home/admin01/kanasta-email-ai/check_availability.js',
        checkin,
        checkout,
        String(adults !== undefined ? adults : 2),
      ];

      const child = spawn('node', args, { timeout: 30000 });

      let stdout = '';
      let stderr = '';

      child.stdout.on('data', (d) => { stdout += d.toString(); });
      child.stderr.on('data', (d) => { stderr += d.toString(); });

      child.on('close', (code, signal) => {
        const result = [
          'Exit code: ' + (code !== null ? code : 'null') + (signal ? ' (signal: ' + signal + ')' : ''),
          '--- stdout ---',
          stdout || '(empty)',
          '--- stderr ---',
          stderr || '(empty)',
        ].join('\n');
        resolve(textResult(result));
      });

      child.on('error', (e) => {
        resolve(textResult('Error spawning check_availability.js: ' + e.message));
      });
    });
  }
);

// Start server
async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
}

main().catch((e) => {
  process.stderr.write('Fatal: ' + e.message + '\n');
  process.exit(1);
});
