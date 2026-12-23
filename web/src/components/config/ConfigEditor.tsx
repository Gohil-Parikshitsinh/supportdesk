import Editor, { type Monaco } from '@monaco-editor/react'
import type { editor as MonacoEditor } from 'monaco-editor'
import * as React from 'react'

import { useTheme } from '@/hooks/useTheme'
import '@/lib/monacoSetup'

import type { ConfigValidationError } from '@/api/pending'

interface ConfigEditorProps {
  value: string
  onChange: (value: string) => void
  errors: ConfigValidationError[]
  warnings: ConfigValidationError[]
}

export function ConfigEditor({ value, onChange, errors, warnings }: ConfigEditorProps) {
  const { theme } = useTheme()
  const editorRef = React.useRef<MonacoEditor.IStandaloneCodeEditor | null>(null)
  const monacoRef = React.useRef<Monaco | null>(null)

  function handleMount(editorInstance: MonacoEditor.IStandaloneCodeEditor, monacoInstance: Monaco) {
    editorRef.current = editorInstance
    monacoRef.current = monacoInstance
  }

  React.useEffect(() => {
    const monacoInstance = monacoRef.current
    const editorInstance = editorRef.current
    if (!monacoInstance || !editorInstance) return
    const model = editorInstance.getModel()
    if (!model) return

    const markers: MonacoEditor.IMarkerData[] = [
      ...errors.map((e) => ({
        severity: monacoInstance.MarkerSeverity.Error,
        message: e.message,
        startLineNumber: e.line,
        startColumn: 1,
        endLineNumber: e.line,
        endColumn: model.getLineMaxColumn(Math.min(e.line, model.getLineCount())),
      })),
      ...warnings.map((w) => ({
        severity: monacoInstance.MarkerSeverity.Warning,
        message: w.message,
        startLineNumber: w.line,
        startColumn: 1,
        endLineNumber: w.line,
        endColumn: model.getLineMaxColumn(Math.min(w.line, model.getLineCount())),
      })),
    ]
    monacoInstance.editor.setModelMarkers(model, 'supportdesk-config', markers)
  }, [errors, warnings])

  return (
    <div className="overflow-hidden rounded-lg border" data-testid="config-editor">
      <Editor
        height="420px"
        defaultLanguage="yaml"
        value={value}
        theme={theme === 'dark' ? 'vs-dark' : 'light'}
        onChange={(v) => onChange(v ?? '')}
        onMount={handleMount}
        options={{
          fontFamily: 'JetBrains Mono, monospace',
          fontSize: 13,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          wordWrap: 'on',
        }}
      />
    </div>
  )
}
