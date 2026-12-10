import {brotliCompressSync, constants, gzipSync} from 'node:zlib'

/** @returns {import('vite').Plugin} */
export function compressedAssets() {
  return {
    name: 'compressed-assets',
    apply: 'build',
    generateBundle: {
      order: 'post',
      handler(_, bundle) {
        for (const file of Object.values(bundle)) {
          if (!/\.(js|css|svg)$/.test(file.fileName)) continue
          const source = Buffer.from(file.type === 'chunk' ? file.code : file.source)
          if (source.length < 1024) continue
          const brotli = brotliCompressSync(source, {params: {[constants.BROTLI_PARAM_QUALITY]: 6}})
          this.emitFile({type: 'asset', fileName: file.fileName + '.br', source: brotli})
          this.emitFile({type: 'asset', fileName: file.fileName + '.gz', source: gzipSync(source, {level: 9})})
        }
      }
    }
  }
}
