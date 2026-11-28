import sources from './question-sources.generated.json' with { type: 'json' }

// Never associate a document with an outdated or unmatched scenario version.
export function questionSource(id: string | null, version: string | null) {
  return sources.find(source => source.id === id && source.version === version) ?? null
}
