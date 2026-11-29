// emem for Visual Studio Code: gives Copilot Chat the emem MCP server.
//
// The extension only tells the editor where the server is. Sign-in, tokens and
// tool calls are the editor's own MCP client talking to the node; this file
// never sees a credential.
'use strict';

const vscode = require('vscode');

const VERSION = '1.0.0';

function settings() {
  const cfg = vscode.workspace.getConfiguration('emem');
  const node = String(cfg.get('node', 'https://emem.dev')).replace(/\/+$/, '');
  const path = cfg.get('allTools', false) ? '/mcp/full' : '/mcp';
  return { node, path };
}

function activate(context) {
  if (!vscode.lm || typeof vscode.lm.registerMcpServerDefinitionProvider !== 'function') {
    vscode.window.showWarningMessage(
      'emem needs VS Code 1.101 or later to add its MCP server. Update VS Code, or add https://emem.dev/mcp with "MCP: Add Server".'
    );
    return;
  }
  const changed = new vscode.EventEmitter();
  context.subscriptions.push(changed);
  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration('emem')) changed.fire();
    })
  );
  context.subscriptions.push(
    vscode.lm.registerMcpServerDefinitionProvider('emem.servers', {
      onDidChangeMcpServerDefinitions: changed.event,
      provideMcpServerDefinitions: () => {
        const { node, path } = settings();
        let uri;
        try {
          uri = vscode.Uri.parse(node + path, true);
        } catch (_) {
          return [];
        }
        if (uri.scheme !== 'https' && !(uri.scheme === 'http' && /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(uri.authority))) {
          return [];
        }
        return [new vscode.McpHttpServerDefinition('emem', uri, {}, VERSION)];
      },
    })
  );
  context.subscriptions.push(
    vscode.commands.registerCommand('emem.openAccount', () =>
      vscode.env.openExternal(vscode.Uri.parse(settings().node + '/account/connect'))
    )
  );
  context.subscriptions.push(
    vscode.commands.registerCommand('emem.openVerify', () =>
      vscode.env.openExternal(vscode.Uri.parse(settings().node + '/verify'))
    )
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
