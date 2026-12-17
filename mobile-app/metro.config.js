const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);
// Limit Metro workers to avoid Node v24 + flow-parser Wasm OOM on Windows
config.maxWorkers = 1;

module.exports = config;

