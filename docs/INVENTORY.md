# WORKSPACE INVENTORY: projects
Scope: qs | Listed Files: 492 (6.49M) | Collapsed Cache Dirs: 10 (65025 files)

## qs (6 files, 31.3K)
- .gitignore | 1.8K 81L
- LICENSE | 10.5K 190L
- Makefile | 18.3K 360L
- project.json | 133B 9L | json:dict(name,port,style)
- README.md | 520B 21L
- requirements.txt | 93B 2L

## qs/bin (9 files, 7.3K)
- qs.py | 877B 35L | cli; fn:build_parser,main
- qs_chrome.py | 795B 27L | cli; fn:main
- qs_diary.py | 789B 28L | cli; fn:main
- qs_food.py | 645B 25L | cli; fn:main
- qs_hostmon.py | 860B 30L | cli; fn:main
- qs_journal.py | 665B 25L | cli; fn:main
- qs_takeout.py | 1018B 36L | cli; fn:build_parser,main
- qs_vlc.py | 1003B 33L | cli; fn:main
- qs_web.py | 857B 32L | cli; fn:build_parser,main

## qs/data (2 files, 30.8K)
- .gitignore | 14B 2L
- quota_calibration.json | 30.8K 1003L | json:dict(schema_version,generated_at,accounts,+15)
- [cache/archive] account/ | 5545 files, 3260.75M (collapsed)
- [cache/archive] analysis/ | 1108 files, 75.18M (collapsed)
- [cache/archive] bundles/ | 1757 files, 243.26M (collapsed)
- [cache/archive] hcip_chats/ | 244 files, 18.34M (collapsed)
- [cache/archive] memory/ | 28 files, 41.2K (collapsed)
- [cache/archive] portal_bundle/ | 23 files, 32.7K (collapsed)
- [cache/archive] raw/ | 1 files, 664B (collapsed)
- [cache/archive] sprints/ | 1 files, 516B (collapsed)
- [cache/archive] stream/ | 56074 files, 3743.31M (collapsed)
- [cache/archive] stream_cas/ | 244 files, 1221.42M (collapsed)

## qs/docs (12 files, 602.8K)
- AGENTS.md | 5.5K 83L
- CHANGELOG.md | 51.1K 820L
- CHROME.md | 7.8K 151L
- CLI.md | 13.2K 167L
- DECISIONS.md | 45.1K 837L
- DESIGN.md | 53.8K 851L
- IMPLEMENTATION.md | 5.7K 106L
- INTERFACE.md | 365.6K 2882L
- ROADMAP.md | 2.1K 37L
- STREAMS.md | 38.0K 675L
- TKO_CHROME.md | 6.1K 117L
- VLC.md | 8.8K 164L

## qs/lib/bash (1 files, 6.8K)
- metaqs.sh | 6.8K 243L

## qs/lib/emacs (2 files, 25.0K)
- metaqs.el | 12.8K 305L
- metaqs.elc | 12.2K bin

## qs/lib/python/mxy/qs (7 files, 52.3K)
- __init__.py | 3.0K 83L | cls:_ExportModule(0m)
- PathMigrator.py | 6.6K 175L | ✓test; cls:PathMigrator(4m:migrate,plan,autoMigrate,formatReport)
- Paths.py | 17.0K 435L | ✓test; cls:Paths(15m:lexicalRel,dataDir,docsDir,binDir,casRoot,accountDir,accounts,snapshotDir,+7)
- ProviderSpec.py | 8.7K 224L | ✓test; cls:ProviderSpec(8m:normalize,normFilter,normModelSlug,isLocalFarmModel,inferModelFromText,inferFromUrl,defaultChatUrl,shortCode)
- ShimCleaner.py | 8.8K 219L | ✓test; cls:ShimCleaner(6m:isShimFile,scanExternalImports,findTargets,clean,configureParser,runCli)
- Stream.py | 8.1K 207L | ✓test; cls:Stream(13m:validateTier,streamName,resolveAccount,resolveScope,streamDir,rawHostDir,interDir,dayLedger,+5)
- WorkspacePaths.py | 147B 7L | ✓test

## qs/lib/python/mxy/qs/cli (7 files, 106.1K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- ChatCmd.py | 25.6K 587L | ✓test; cls:_ExplicitLimitAction(0m),_AliasSubparsers(1m),+1
- MaintCmd.py | 15.4K 363L | ✓test; cls:_VerbosityAction(0m),MaintCmd(6m:configMaint,configGet,runMigratePaths,runSprintPack,runMaint,runGet)
- MemoryQuotaCmd.py | 7.1K 161L | ✓test; cls:_AliasSubparsers(1m),MemoryQuotaCmd(4m:configMemory,configQuota,runMemory,runQuota)
- QsCli.py | 18.2K 410L | ✓test; cls:QsCli(6m:buildParser,buildLegacyParser,normalizeArgv,runClean,runLegacy,main)
- StreamCmd.py | 26.3K 684L | ✓test; cls:StreamCmd(9m:configureParser,buildStreams,collectStats,searchStreams,listStreams,formatBuild,formatStats,formatSearch,+1)
- StreamRegistry.py | 10.9K 279L | ✓test; cls:StreamRegistry(9m:discover,errors,listStreams,get,require,hostCliMap,allCliMap,instantiate,+1)

## qs/lib/python/mxy/qs/daily (4 files, 43.8K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- DailyHtmlRenderer.py | 18.1K 424L | ✓test; cls:DailyHtmlRenderer(5m:streamColor,formatTime,formatDuration,renderDay,renderIndex)
- DailyTimelineCli.py | 9.4K 250L | ✓test; cls:DailyTimelineCli(4m:configureParser,buildTimelines,formatReport,runCli)
- DayTimelineLoader.py | 13.6K 353L | ✓test; cls:DayTimelineLoader(5m:discoverStreams,listDates,normalizeEvent,loadDay,loadRange)

## qs/lib/python/mxy/qs/diary (6 files, 44.2K)
- __init__.py | 961B 30L | cls:_DiaryPackage(0m)
- DiaryCli.py | 11.8K 280L | ✓test; cls:DiaryCli(7m:buildParser,renderWebHtml,makeWebServer,runPersonas,runTurn,runChat,main)
- DiaryContextLoader.py | 9.0K 228L | ✓test; cls:DiaryContextLoader(6m:localQsDir,personasDir,listPersonas,loadPersona,loadContext,buildSystemPrompt)
- DiarySession.py | 7.3K 183L | ✓test; cls:DiarySession(4m:routeInfo,systemPrompt,history,sendTurn)
- DiaryStore.py | 9.4K 249L | ✓test; cls:DiaryStore(7m:diaryDir,sessionsDir,mintSessionId,sessionPath,loadSession,listSessions,appendTurn)
- LanEndpointGuard.py | 5.8K 167L | ✓test; cls:LanEndpointGuard(6m:isLocalHost,isCloudModel,validateEndpoint,validateModel,validateRoute,resolveUrl)

## qs/lib/python/mxy/qs/memory (5 files, 89.3K)
- __init__.py | 310B 11L
- MemoryHarvester.py | 21.7K 566L | ✓test; cls:MemoryHarvester(7m:discoverTargets,inferProvenance,harvestMd,dedupRecords,harvestCorpus,configureParser,runCli)
- MemoryRenderer.py | 23.8K 617L | ✓test; cls:MemoryRenderer(7m:cleanText,extractSummary,scanSummaries,renderMemoryMd,renderStoriesMd,buildStoreParser,runStoreCli)
- MemoryStore.py | 20.5K 542L | ✓test; cls:MemoryStore(12m:cleanText,validateRecord,parsePayload,loadRecords,upsertRecords,archiveRecord,renderMemoryMd,renderStoriesMd,+4)
- TwinCompiler.py | 22.9K 596L | ✓test; cls:TwinCompiler(10m:projectTier,renderTimelineMd,renderValuesMd,renderModelsMd,renderStyleMd,renderPersonaMd,compileTier,compileAll,+2)

## qs/lib/python/mxy/qs/privacy (3 files, 43.2K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- PrivacyAuditor.py | 12.4K 298L | ✓test; cls:PrivacyAuditor(5m:fromPaths,audit,formatReport,configureParser,runCli)
- SensitivityClassifier.py | 28.2K 731L | ✓test; cls:SensitivityClassifier(15m:fromPaths,normalizeTier,normalizeFilter,tierRank,isAllowed,resolveAudience,templateConfig,classify,+7)

## qs/lib/python/mxy/qs/proto (8 files, 89.0K)
- __init__.py | 1.3K 46L | cls:_ProtoPackage(0m)
- DayLedgerAdapter.py | 7.7K 208L | ✓test; cls:DayLedgerAdapter(9m:isValidYmd,dayPath,existingPaths,loadDay,writeDay,appendDay,pruneDay,listDates,+1)
- EntryCodec.py | 10.4K 310L | ✓test; cls:EntryCodec(11m:formatDate,parseDate,escapeText,unescapeText,joinUrls,splitUrls,coerceValues,toEntryDict,+3)
- EventFrameStore.py | 8.5K 240L | ✓test; cls:EventFrameStore(7m:writeEvents,appendEvents,iterEvents,readEvents,verifyFile,convertJsonl,exportJsonl)
- EventSchema.py | 18.3K 476L | ✓test; cls:EventSchema(12m:messageClass,hasProtobuf,normalizeEvent,fromDayRecord,toDayRecord,residualKeys,encodePure,decodePure,+4)
- EventWireCodec.py | 16.9K 440L | ✓test; cls:EventWireCodec(9m:encodeVarint,decodeVarint,skipField,encodeDoubles,decodeDoubles,encodeWire,decodeWire,renderText,+1)
- FrameCodec.py | 11.0K 309L | ✓test; cls:FrameCodec(10m:isGzipPath,encodeVarint,decodeVarint,encodeFrame,encodeFrames,iterStream,readFrames,writeFrames,+2)
- ProtoCli.py | 14.9K 371L | ✓test; cls:ProtoCli(8m:defaultOutPath,discoverTargets,formatStatsTable,formatVerifyTable,auditResiduals,formatResiduals,configureParser,runCli)

## qs/lib/python/mxy/qs/streams (6 files, 63.3K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- BaseStreamCli.py | 6.4K 170L | ✓test; cls:BaseStreamCli(9m:emitOutput,renderKvTable,formatDuration,resolveTz,formatHostScope,addHostIngestArgs,addHostStatsArgs,addHostSearchArgs,+1)
- BaseTier1Store.py | 13.2K 357L | ✓test; cls:BaseTier1Store(8m:watermarksPath,loadWatermarks,saveWatermarks,hasSha,readBySha,iterRecords,ingestSources,stats)
- BaseTimelineStore.py | 5.8K 156L | ✓test; cls:BaseTimelineStore(5m:daysDir,indexPath,loadIndex,writeIndex,resetLedgers)
- HostLayout.py | 21.8K 599L | ✓test; cls:HostLayout(10m:defaultHostRoot,resolveZone,parseMetaTs,parseV2Ts,emacsWatermarkKey,bashWatermarkKey,inferEmacsHost,inferBashMeta,+2)
- HostStream.py | 13.5K 340L | ✓test; cls:HostStream(9m:tier1Store,timelineStore,defaultSources,resolveSources,discoverHosts,getRaw,splitRaw,cleanRaw,+1)

## qs/lib/python/mxy/qs/streams/bash (8 files, 98.0K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- BashCli.py | 10.8K 269L | ✓test; cls:BashCli(5m:formatIngest,formatStats,formatSearch,configureParser,runCli)
- BashStream.py | 8.3K 220L | ✓test; cls:BashStream(5m:tier1Store,timelineStore,cleanRaw,search,ingest)
- CommandClassifier.py | 11.0K 310L | ✓test; cls:CommandClassifier(4m:splitPipeline,stripWrappers,extractVerbs,classify)
- HistoryParser.py | 24.0K 650L | ✓test; cls:HistoryParser(10m:parseTimestamp,inferMeta,parseSessionHeader,parseMetaCommand,parseV2Line,buildRecord,iterStream,iterFile,+2)
- SecretRedactor.py | 8.2K 249L | ✓test; cls:SecretRedactor(4m:redact,redactText,hasSecrets,redactEnvMap)
- Tier1Store.py | 8.9K 243L | ✓test; cls:Tier1Store(3m:ingestFile,ingestSources,stats)
- TimelineStore.py | 24.2K 601L | ✓test; cls:TimelineStore(6m:recordToEvent,buildSessions,upsertRecords,rebuildIndex,search,stats)

## qs/lib/python/mxy/qs/streams/chrome (8 files, 145.0K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- ChromeCli.py | 16.1K 382L | ✓test; cls:ChromeCli(7m:formatIngest,formatStats,formatSearch,buildParser,configureParser,runCli,main)
- ChromeStream.py | 16.2K 395L | ✓test; cls:ChromeStream(10m:resolveProfile,chromeRoot,discoverProfiles,interDir,tier1Store,timelineStore,getRaw,splitRaw,+2)
- DwellStitcher.py | 22.9K 604L | ✓test; cls:DwellStitcher(7m:dedupVisits,collapseAuthChains,synthesizeVisits,extractSearches,buildSessions,stitchAll,summarize)
- HistoryReader.py | 29.2K 748L | ✓test; cls:HistoryReader(15m:validateProfile,defaultChromeRoot,discoverProfiles,discoverLogs,parseTimestamp,dedupKey,parseLine,iterLogFile,+7)
- Tier1Store.py | 22.1K 589L | ✓test; cls:Tier1Store(12m:watermarksPath,fileSha256,loadWatermarks,saveWatermarks,loadFileWatermarks,saveFileWatermarks,ingestLogs,hasSha,+4)
- TimelineStore.py | 27.4K 678L | ✓test; cls:TimelineStore(10m:daysDir,indexPath,visitToEvent,searchToEvent,sessionToEvent,loadIndex,upsertRecords,rebuildIndex,+2)
- UrlScrubber.py | 8.6K 270L | ✓test; cls:UrlScrubber(5m:isSensitiveParam,isAuthRedirect,normalizeDomain,extractSearch,scrubUrl)

## qs/lib/python/mxy/qs/streams/dmarc (6 files, 73.4K)
- __init__.py | 364B 13L
- DmarcAlignmentAuditor.py | 10.0K 262L | ✓test; cls:DmarcAlignmentAuditor(3m:dnsChecklist,auditDomain,auditReports)
- DmarcCli.py | 15.4K 390L | ✓test; cls:DmarcCli(6m:configureParser,formatIngest,formatAudit,formatStats,runCli,main)
- DmarcReportArchiver.py | 20.1K 559L | ✓test; cls:DmarcReportArchiver(5m:extractMimeAttachments,extractPayloads,ingestPayloads,ingestImap,loadReports)
- DmarcStream.py | 12.8K 331L | ✓test; cls:DmarcStream(4m:archiver,getRaw,splitRaw,cleanRaw)
- DmarcXmlParser.py | 14.8K 368L | ✓test; cls:DmarcXmlParser(6m:isSupportedName,dedupKey,unpackPayload,parseXml,parseBytes,parseFile)

## qs/lib/python/mxy/qs/streams/emacs (8 files, 104.0K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- BufferScrubber.py | 17.6K 463L | ✓test; cls:BufferScrubber(8m:scrubBuffer,scrubPath,scrubCommand,scrubHeading,scrubTramp,inferProject,classifyMode,scrubEntry)
- DwellSynthesizer.py | 24.1K 608L | ✓test; cls:DwellSynthesizer(4m:dedupRecords,clampIntervals,synthesize,summarizeDwell)
- EmacsCli.py | 10.8K 267L | ✓test; cls:EmacsCli(5m:formatIngest,formatStats,formatSearch,configureParser,runCli)
- EmacsLogReader.py | 19.0K 526L | ✓test; cls:EmacsLogReader(10m:normEvent,parseTimestamp,inferMeta,parseV2Line,parseLine,buildRecord,iterStream,iterFile,+2)
- EmacsStream.py | 7.2K 200L | ✓test; cls:EmacsStream(4m:tier1Store,timelineStore,search,ingest)
- Tier1Store.py | 6.6K 183L | ✓test; cls:Tier1Store(2m:ingestFile,ingestSources)
- TimelineStore.py | 16.0K 385L | ✓test; cls:TimelineStore(5m:focusToEvent,upsertRecords,rebuildIndex,search,stats)

## qs/lib/python/mxy/qs/streams/food (6 files, 44.7K)
- __init__.py | 1.7K 50L | cls:_FoodPkgModule(0m)
- FoodCli.py | 10.6K 264L | ✓test; cls:FoodCli(7m:configureParser,buildParser,formatIngest,formatStats,formatSearch,runCli,main)
- FoodExportReader.py | 9.8K 270L | ✓test; cls:FoodExportReader(6m:normScope,toUtcIso,parseLine,readFromOffset,readFile,discoverFiles)
- FoodStream.py | 7.4K 207L | ✓test; cls:FoodStream(8m:discoverSources,tier1Store,timelineStore,getRaw,splitRaw,cleanRaw,stats,search)
- Tier1Store.py | 6.2K 172L | ✓test; cls:Tier1Store(3m:recordsByScope,discoveredScopes,stats)
- TimelineStore.py | 9.0K 230L | ✓test; cls:TimelineStore(5m:recordToEvent,upsertRecords,rebuildIndex,stats,search)

## qs/lib/python/mxy/qs/streams/hostmon (6 files, 54.1K)
- __init__.py | 1.1K 36L | cls:_HostmonPackage(0m)
- EpisodeReader.py | 14.1K 387L | ✓test; cls:EpisodeReader(7m:normHost,inferHost,discoverFiles,episodeId,contentSha,parseRecord,readFromOffset)
- HostmonCli.py | 9.7K 260L | ✓test; cls:HostmonCli(7m:configureParser,buildParser,formatIngest,formatStats,formatSearch,runCli,main)
- HostmonStream.py | 6.4K 181L | ✓test; cls:HostmonStream(4m:defaultSources,tier1Store,timelineStore,search)
- Tier1Store.py | 6.1K 166L | ✓test; cls:Tier1Store(3m:recordsByHost,discoveredHosts,stats)
- TimelineStore.py | 16.7K 423L | ✓test; cls:TimelineStore(5m:recordToEvent,upsertRecords,rebuildIndex,stats,search)

## qs/lib/python/mxy/qs/streams/journal (6 files, 44.2K)
- __init__.py | 1.3K 46L | cls:_JournalPackage(0m)
- JournalCli.py | 9.7K 229L | ✓test; cls:JournalCli(7m:configureParser,buildParser,formatIngest,formatStats,formatSearch,runCli,main)
- JournalStream.py | 7.4K 212L | ✓test; cls:JournalStream(8m:discoverSources,tier1Store,timelineStore,getRaw,splitRaw,cleanRaw,stats,search)
- OrgDayParser.py | 11.9K 339L | ✓test; cls:OrgDayParser(6m:normScope,extractUrls,parseClockTime,buildTimestamp,parseText,parseFile)
- Tier1Store.py | 6.1K 170L | ✓test; cls:Tier1Store(2m:recordsByScope,stats)
- TimelineStore.py | 7.8K 201L | ✓test; cls:TimelineStore(4m:toQsEvent,upsertRecords,stats,search)

## qs/lib/python/mxy/qs/streams/vlc (7 files, 93.3K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- PlaybackSynthesizer.py | 20.0K 515L | ✓test; cls:PlaybackSynthesizer(3m:mergeIntervals,synthesize,summarizeSessions)
- Tier1Store.py | 9.1K 255L | ✓test; cls:Tier1Store(3m:watermarkKey,ingestFile,ingestSources)
- TimelineStore.py | 19.3K 480L | ✓test; cls:TimelineStore(5m:recordToEvent,upsertRecords,rebuildIndex,search,stats)
- VlcCli.py | 14.7K 364L | ✓test; cls:VlcCli(7m:parseTzOverrides,formatIngest,formatStats,formatSearch,buildParser,configureParser,runCli)
- VlcLogReader.py | 16.5K 497L | ✓test; cls:VlcLogReader(7m:parseTs,decodeMedia,parseAction,parseLine,iterText,iterFile,inferHost)
- VlcStream.py | 11.1K 304L | ✓test; cls:VlcStream(6m:defaultSources,tier1Store,timelineStore,getRaw,search,ingest)

## qs/lib/python/mxy/qs/takeout (12 files, 184.0K)
- __init__.py | 2.6K 75L | cls:_ExportModule(0m)
- AcquisitionGuide.py | 11.7K 280L | ✓test; cls:AcquisitionGuide(2m:renderOverview,renderGuide)
- ActivityCell.py | 19.2K 536L | ✓test; cls:_CellShimMeta(0m),ActivityCell(8m:htmlDigest,jsonDigest,primaryUrl,rightImgSrcs,fromHtmlFragment,fromJsonItem,toRecordDict,fromRecordDict)
- ArchiveImporter.py | 25.8K 675L | ✓test; cls:ArchiveImporter(8m:parseArchiveName,discoverGroups,validateMemberPath,extractSafely,resolveAccount,importDownloads,configureParser,runCli)
- Attachment.py | 11.2K 319L | ✓test; cls:Attachment(8m:parseFilename,isArtifactName,buildNameIndex,indexSnapshotDir,resolveHref,applyCasResult,toDict,fromDict)
- HtmlConverter.py | 15.3K 425L | ✓test; cls:_DomBuilder(4m),HtmlConverter(3m:chooseCodeFence,formatInlineCode,htmlToMd)
- HtmlReader.py | 17.5K 475L | ✓test; cls:HtmlReader(8m:iterHtmlText,iterHtmlFile,loadCellMap,readManifest,iterManifest,iterActivityDir,compactToCas,compactHtmlToCas)
- JsonReader.py | 8.2K 245L | ✓test; cls:JsonReader(3m:iterStream,iterFile,iterText)
- ProgressReporter.py | 17.7K 506L | ✓test; cls:ProgressReporter(15m:forStderr,forStdout,coerce,scoped,isEnabled,reset,snapshot,formatLine,+7)
- StreamRouter.py | 16.1K 418L | ✓test; cls:StreamRouter(9m:registerHostClis,hostCliHandlers,ingestGmail,ingestGchat,ingestContacts,ingestMyActivity,ingestChrome,ingestSecondary,+1)
- TakeoutCatalog.py | 14.9K 239L | ✓test; cls:TakeoutCatalog(9m:allServices,byDataId,byFolder,byStream,byTier,activeServices,resolve,tierSummary,+1)
- TakeoutExtractor.py | 23.7K 592L | ✓test; cls:TakeoutExtractor(6m:resolveAccount,classifyServices,extractDownloads,formatSummary,configureParser,runCli)

## qs/lib/python/mxy/qs/takeout/chrome (9 files, 125.5K)
- __init__.py | 2.4K 70L | cls:_ExportModule(0m)
- BookmarksHtmlParser.py | 10.3K 301L | ✓test; cls:_NetscapeParser(4m),BookmarksHtmlParser(6m:findBookmarksFile,normTimestamp,normalizeItem,iterStream,iterText,iterFile)
- ChromeHistoryStreamer.py | 13.8K 404L | ✓test; cls:ChromeHistoryStreamer(7m:findHistoryFile,normTimestamp,normTransition,normalizeItem,iterStream,iterText,iterFile)
- ChromeMetaParser.py | 12.3K 366L | ✓test; cls:ChromeMetaParser(9m:findMetaFiles,isSensitiveKey,scrubValue,normExtension,normSetting,iterExtensions,iterSyncSettings,parseExtensions,+1)
- ChromeTakeoutCli.py | 12.3K 273L | ✓test; cls:ChromeTakeoutCli(8m:configureParser,buildParser,formatIngest,formatStats,formatSearch,formatBookmarks,runCli,main)
- ChromeTakeoutStream.py | 14.4K 365L | ✓test; cls:ChromeTakeoutStream(8m:tier1Store,timelineStore,discoverSnapshots,getRaw,splitRaw,cleanRaw,ingest,reconstruct)
- Tier1Store.py | 23.8K 593L | ✓test; cls:Tier1Store(9m:manifestPathFor,discoverSources,verifyManifest,compactDir,iterManifest,iterRecords,readBySha,stats,+1)
- TimelineStore.py | 27.9K 695L | ✓test; cls:TimelineStore(11m:daysDir,indexPath,visitToEvent,bookmarkToEvent,buildFolderTree,loadMeta,upsertRecords,rebuildIndex,+3)
- VisitUnifier.py | 8.3K 226L | ✓test; cls:VisitUnifier(6m:count,addLocalVisit,loadTier2,loadSqlite,matchVisit,unifyVisits)

## qs/lib/python/mxy/qs/takeout/contacts (9 files, 172.0K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- ContactMerger.py | 29.3K 717L | ✓test; cls:ContactMerger(7m:normEmail,normName,normPhone,personId,fromCard,mergePair,mergeAll)
- ContactsCli.py | 15.7K 310L | ✓test; cls:ContactsCli(7m:formatIngest,formatStats,formatLookup,formatSearch,formatReconstruct,configureParser,runCli)
- ContactsStream.py | 21.0K 527L | ✓test; cls:ContactsStream(8m:tier1Store,personDirectory,discoverTargets,getRaw,splitRaw,cleanRaw,ingest,reconstruct)
- PersonDirectory.py | 21.4K 564L | ✓test; cls:PersonDirectory(12m:personsPath,dirIndexPath,indexPath,loadPersons,loadDirIndex,lookupPerson,lookupEmail,lookupPhone,+4)
- SidecarArchiver.py | 19.9K 525L | ✓test; cls:SidecarArchiver(8m:isSidecar,listSidecars,ensureGateway,parseStem,archiveFile,archiveLabelDir,linkCards,resolveBlob)
- Tier1Store.py | 21.4K 537L | ✓test; cls:Tier1Store(14m:manifestPathFor,treeManifestPath,unitSha256,buildUnit,archivePhoto,compactVcf,discoverTree,compactTree,+6)
- TreeStore.py | 17.0K 431L | ✓test; cls:TreeStore(4m:manifestPath,discover,compact,reconstruct)
- VcardParser.py | 23.6K 648L | ✓test; cls:VcardParser(9m:unfoldLines,decodeQp,parseProp,decodePhoto,snapshotRev,parseCard,iterStream,iterFile,+1)

## qs/lib/python/mxy/qs/takeout/gchat (8 files, 118.4K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- AttachmentArchiver.py | 8.1K 232L | ✓test; cls:AttachmentArchiver(6m:isCoreFile,listAttachments,ensureGateway,archiveFile,archiveGroupDir,bindMessageMeta)
- ChatStreamer.py | 20.6K 564L | ✓test; cls:ChatStreamer(8m:groupSlug,parseTimestamp,readGroupInfo,normalizeMessage,iterStream,iterFile,iterText,iterGroupDir)
- GchatCli.py | 18.4K 451L | ✓test; cls:GchatCli(7m:resolveAccount,formatIngest,formatStatus,formatThread,formatMutations,configureParser,runCli)
- GchatStream.py | 16.7K 436L | ✓test; cls:GchatStream(8m:tier1Store,threadStore,groupsDir,discoverTargets,getRaw,splitRaw,cleanRaw,ingest)
- ThreadStitcher.py | 10.0K 279L | ✓test; cls:ThreadStitcher(6m:normOwnerEmails,scoreMessage,nativeThreadId,gapThreadId,stitchGroup,summarizeThreads)
- ThreadStore.py | 17.4K 451L | ✓test; cls:ThreadStore(12m:groupsDir,threadsDir,indexPath,groupPath,threadPath,messageToEvent,loadGroup,loadThread,+4)
- Tier1Store.py | 24.6K 648L | ✓test; cls:Tier1Store(11m:groupStore,manifestPathFor,logicalIndexPath,mutationsPath,unitSha256,loadMutations,compactGroup,verifyParity,+3)

## qs/lib/python/mxy/qs/takeout/gemini (9 files, 4.7K)
- __init__.py | 2.5K 72L | cls:_ExportModule(0m)
- Chat.py | 295B 13L | ✓test
- ChatCatalogHeaderCache.py | 280B 7L | ✓test; cls:ChatCatalogHeaderCache(0m)
- ChatDigestBundler.py | 265B 7L | ✓test; cls:ChatDigestBundler(0m)
- CorpusBatchManifestBuilder.py | 287B 7L | ✓test; cls:CorpusBatchManifestBuilder(0m)
- CorpusSprintPacker.py | 256B 7L | ✓test; cls:CorpusSprintPacker(0m)
- CorpusWavePreflight.py | 261B 7L | ✓test; cls:CorpusWavePreflight(0m)
- GeminiChatMirrorStore.py | 280B 7L | ✓test; cls:GeminiChatMirrorStore(0m)
- Prompt.py | 252B 7L | ✓test

## qs/lib/python/mxy/qs/takeout/gemini/catalog (11 files, 217.3K)
- __init__.py | 803B 26L
- ArchetypeClassifier.py | 8.9K 230L | ✓test; cls:ArchetypeClassifier(3m:classifyChat,classifyArchetype,summarizeCatalog)
- ChatCatalog.py | 30.5K 647L | ✓test; cls:ChatCatalog(9m:discoverAccounts,normSelector,resolveChat,canonicalDigestRel,listChats,loadSprintIndex,formatListTable,bundleChats,+1)
- ChatSearcher.py | 25.8K 583L | ✓test; cls:ChatSearcher(10m:compileQuery,matchesHeader,matchesChat,extractSnippet,scanTranscriptFile,scanChatFallback,scanSidecars,search,+2)
- ChatSelector.py | 15.5K 392L | ✓test; cls:ChatSelector(9m:discoverAccounts,normSelector,extractScopeId,parseSelectors,headerRankKey,groupHeaders,loadSprintMap,resolveChat,+1)
- HeaderCache.py | 23.8K 611L | ✓test; cls:HeaderCache(11m:cachePath,sourceFlag,assignAccountCodes,scanArtifactMaps,buildHeaderFromRaw,buildHeaderChat,hydrateChat,loadHeadersStats,+3)
- IndexCompiler.py | 25.5K 584L | ✓test; cls:IndexCompiler(9m:cleanPlainLine,extractFirstSent,parseSummaryMd,readChatSynthesis,buildFallbackRows,resolveMonthSlug,renderRootMd,renderShardMd,+1)
- ProvenanceReporter.py | 24.5K 558L | ✓test; cls:ProvenanceReporter(8m:normSource,comboLabel,inspectGroup,summarizeRows,analyzeCatalog,analyzeWindow,formatReport,runQuotaCli)
- RawHeaderExtractor.py | 23.0K 480L | ✓test; cls:RawHeaderExtractor(11m:matchSprintBlobs,inferSprintId,resolveArtifacts,readJsonMapping,extractRawProvider,loadRawPayload,inferRawTitle,classifyRawArch,+3)
- TitleAuditor.py | 30.1K 653L | ✓test; cls:TitleAuditor(9m:loadSprintLedgers,readSummarySignals,inferScopeSprint,buildCompactTitle,auditChat,auditCatalog,formatReport,configureParser,+1)
- TitleNormalizer.py | 9.0K 224L | ✓test; cls:TitleNormalizer(7m:isCanonicalScope,normScope,mapSprintPrefix,extractSprint,splitSeries,formatDateLabel,fitTitle)

## qs/lib/python/mxy/qs/takeout/gemini/corpus (8 files, 178.8K)
- __init__.py | 310B 11L
- EpochArchiver.py | 23.5K 559L | ✓test; cls:EpochArchiver(16m:normEpoch,normReanalyzeMin,promptSha12,promptSha12File,parseSummaryEpoch,parseDetailsEpoch,formatEpochLines,formatEpochPrompt,+8)
- LegacyMigrator.py | 15.8K 416L | ✓test; cls:LegacyMigrator(12m:parseLayerA,parseLayerB,isLegacyText,isLegacySummary,nextFreeDest,formatRelPair,promoteSummary,promoteTree,+4)
- ManifestBuilder.py | 33.1K 626L | ✓test; cls:ManifestBuilder(8m:normWaveMode,loadTemplate,renderTemplate,resolveHcipFiles,classifySizing,buildChatManifest,buildAudioxQueue,renderFamilyDigest)
- MegaChatSplitter.py | 19.5K 426L | ✓test; cls:MegaChatSplitter(6m:splitParts,hasPartSummaries,expandSession,expandAudioxItem,buildPartBatch,buildAudioxBatch)
- SprintPacker.py | 26.5K 591L | ✓test; cls:SprintPacker(6m:validateSchema,resolveWaveCtx,renderCaptureText,archivePreV29,buildChatWaves,buildAudioxWaves)
- StrategyChatExporter.py | 29.4K 690L | ✓test; cls:StrategyChatExporter(9m:defaultOutDir,manifestPath,stripBoilerplate,buildFolderSlug,classifyChat,exportChatFolder,exportChats,configureParser,+1)
- WavePreflight.py | 30.8K 643L | ✓test; cls:WavePreflight(11m:formatKb,isSafeRelPath,validateSchema,formatWaveNaming,expandDetails,expandDrySession,measureStaticCtx,summarizeWaves,+3)

## qs/lib/python/mxy/qs/takeout/gemini/digest (12 files, 330.1K)
- __init__.py | 828B 26L
- ChatHtmlRenderer.py | 31.3K 652L | ✓test; cls:ChatHtmlRenderer(9m:renderMarkdown,renderJsonNode,loadChatDict,resolveSource,renderHtml,openBrowser,renderToFile,configureParser,+1)
- DigestBundler.py | 25.7K 535L | ✓test; cls:DigestBundler(15m:validateMode,normYmdBound,parseTurnsFilter,estimateTokens,formatBytes,formatTurnFiles,collapseProbeMd,collapseReadMd,+7)
- FailureDigestor.py | 49.7K 739L | ✓test; cls:FailureDigestor(12m:extractManifest,summarizeModeB,cleanDiagPrompt,stripGhostTurns,splitPostSprintTurns,computeActiveExec,partitionEpisodes,formatOneShot,+4)
- ForensicPacker.py | 40.7K 743L | ✓test; cls:ForensicPacker(11m:parseSelectors,loadAuditState,saveAuditState,selectTargetIds,computeMetrics,renderScorecard,renderMultiPack,resolveMcScope,+3)
- ProseStubber.py | 17.8K 483L | ✓test; cls:ProseStubber(6m:formatBytes,collapseProbeMd,collapseReadMd,compressRespMd,stubMd,stubResponse)
- SprintAuditWaveExporter.py | 28.7K 615L | ✓test; cls:SprintAuditWaveExporter(9m:deltaPackPath,engineAuditPath,ensureEngineAuditDoc,loadReducerTemplate,renderReducerPrompt,exportAuditWaves,buildDeltaPack,configureParser,+1)
- SprintEpisodeLedger.py | 31.4K 692L | ✓test; cls:SprintEpisodeLedger(10m:ledgerPath,paretoPath,inferEngineVersion,extractFailureSignals,buildChatEpisodes,loadEpisodes,syncLedger,summarizeEras,+2)
- ThrashDetector.py | 26.6K 605L | ✓test; cls:ThrashDetector(11m:ledgerPath,paretoPath,detectDupChips,detectCannedError,detectGhostRepair,analyzeChat,loadLedger,syncLedger,+3)
- ThrashEraScorer.py | 18.9K 403L | ✓test; cls:ThrashEraScorer(12m:fmtTok,parseSemver,classifyEra,resolveVersion,enrichTargets,scoreCohort,compareEras,buildCauseRows,+4)
- TierAuditAnalyzer.py | 31.8K 681L | ✓test; cls:TierAuditAnalyzer(9m:fileCountBucket,classifyPatchVsFile,inferTurnModel,enrichEpisode,loadTierConfig,recommendTiers,auditEpisodes,renderWorkerCard,+1)
- TranscriptExporter.py | 26.7K 584L | ✓test; cls:TranscriptExporter(10m:normSha256,resolveSafePath,verifyFileBlock,verifyPatchBlock,formatReceiptLine,debloatPromptMd,debloatResponseMd,renderTranscript,+2)

## qs/lib/python/mxy/qs/takeout/gemini/model (8 files, 116.5K)
- __init__.py | 309B 11L
- Chat.py | 20.3K 542L | ✓test; cls:Chat(15m:upsertTurn,backfillMeta,dedupTurns,mergeChat,alignTurns,auditConflicts,inferTitle,title,+7)
- ChatMerger.py | 14.8K 384L | ✓test; cls:ChatMerger(6m:dedupTurns,dpAlignAnchors,alignTurns,auditConflicts,inferTitle,summaryStats)
- Prompt.py | 6.0K 169L | ✓test; cls:Prompt(5m:normGear,leadingGear,attachmentNames,toDict,fromDict)
- Response.py | 10.3K 287L | ✓test; cls:Response(5m:countCodeBlocks,parseTelemetry,extractMeta,toDict,fromDict)
- ThinkingTokenCalibrator.py | 13.2K 303L | ✓test; cls:ThinkingTokenCalibrator(9m:resolveFamily,normGear,extractThoughtSec,summaryFloorTokens,calibrateTurn,splitTierCosts,attachmentExt,parseAudioSpanSec,+1)
- Turn.py | 25.9K 594L | ✓test; cls:Turn(16m:normProvider,normSource,computeId,normPrompt,matchPrompts,detectDivergence,allAttachments,upgradePrompt,+8)
- TurnMergePolicy.py | 25.9K 730L | ✓test; cls:TurnMergePolicy(13m:hasSubsecPrecision,tsMatchCrossFmt,upgradeTsPrecision,stripFencedCode,hasCitationRedact,isRedactedPair,shouldUpgradeResp,normPromptMatch,+5)

## qs/lib/python/mxy/qs/takeout/gemini/quota (12 files, 291.5K)
- __init__.py | 1013B 29L
- ChatInspector.py | 27.8K 574L | ✓test; cls:ChatInspector(7m:resolveChat,loadCanonical,sourceMatrix,inspectChat,formatReport,configureParser,runCli)
- CostCalibrator.py | 27.7K 587L | ✓test; cls:CostCalibrator(12m:rateCardFor,calibrateRate,estimateThinking,priceTurn,enrichTurns,emptySummary,addCostRow,summarizeRows,+4)
- ImpactParser.py | 18.3K 429L | ✓test; cls:ImpactParser(9m:normRelPath,isClassSymbol,extractBlocks,parseSymbols,parsePatchUnits,extractLedgerSets,applyFileBlock,applyPatchBlock,+1)
- QuotaFormatter.py | 27.2K 539L | ✓test; cls:QuotaFormatter(9m:fmtTok,renderProviders,renderByModel,renderWindows,renderCostRoi,renderByChat,renderChatTurns,renderGlidepath,+1)
- QuotaGraphRenderer.py | 34.6K 624L | ✓test; cls:QuotaGraphRenderer(9m:ultraBreakEvenUsd,defaultOutPath,buildChatSeries,buildDailySeries,renderChatSvg,renderDailySvg,renderRoiBanner,renderHtml,+1)
- QuotaReporter.py | 41.6K 683L | ✓test; cls:QuotaReporter(12m:timeBounds,turnGear,attTokens,turnTelemetry,peakWindows,dailyRollups,subRoi,chatCosts,+4)
- QuotaSeriesBuilder.py | 13.3K 289L | ✓test; cls:QuotaSeriesBuilder(5m:ultraBreakEvenUsd,niceCeil,chooseOutScale,buildChatSeries,buildDailySeries)
- SprintQuotaCalibrator.py | 37.8K 684L | ✓test; cls:SprintQuotaCalibrator(10m:calibrationPath,loadTierConfig,normModelGear,extractUsageObs,correlateDeltas,calibrate,estimateDrain,formatTable,+2)
- TurnExtractor.py | 11.4K 287L | ✓test; cls:TurnExtractor(9m:splitAnchor,parseTurnSpec,chooseFence,wrapFence,resolveChat,extractTurn,formatOutput,configureParser,+1)
- WeeklyGlidepathCalculator.py | 18.6K 480L | ✓test; cls:WeeklyGlidepathCalculator(7m:parseAnchor,cycleWindow,loadSnapshot,loadBurnRates,buildSchedule,batchCapacity,calculate)
- WorkImpactScorer.py | 32.4K 666L | ✓test; cls:WorkImpactScorer(12m:ledgerPath,reportPath,extractBlocks,parseSymbols,parsePatchUnits,scoreChat,scoreEpisode,loadLedger,+4)

## qs/lib/python/mxy/qs/takeout/gemini/store (10 files, 249.1K)
- __init__.py | 766B 25L
- ActivityParser.py | 23.5K 589L | ✓test; cls:ActivityParser(8m:resolveTzinfo,parseTimestamp,extractChatId,splitPromptedHtml,parseEventCell,parseCell,parseCellsToChats,parseSnapshotDir)
- ChatMirrorStore.py | 39.8K 656L | ✓test; cls:ChatMirrorStore(16m:resolveAccountSlug,ensureGitignored,sanitizeChatUid,chatMirrorDir,turnMirrorDir,abortedAttemptDir,directMirrorPath,syncDirectLink,+8)
- ChatSyncAuditor.py | 32.9K 638L | ✓test; cls:ChatSyncAuditor(12m:hydrateMirrorTurns,findOrphanTurnDirs,pruneOrphanDirs,syncMirrorDir,inspectSingleChat,compareChatPair,reconcileChatPair,findStaleDayRows,+4)
- DateShadowHealer.py | 30.6K 659L | ✓test; cls:DateShadowHealer(12m:loadSlotRecords,assembleChat,findShadows,healTurns,healChatPair,syncInterChat,buildSimState,normTurnHashes,+4)
- GeminiStream.py | 20.3K 515L | ✓test; cls:GeminiStream(8m:listSnapshotFiles,archiveAttachments,intermediaryStore,resolveSnapshots,getRaw,splitRaw,ingest,cleanRaw)
- IntermediaryStore.py | 27.5K 700L | ✓test; cls:IntermediaryStore(15m:isValidYmd,chatsDir,daysDir,indexPath,clearStore,loadChat,iterChats,loadEvents,+7)
- JsonTurnBuilder.py | 16.8K 444L | ✓test; cls:JsonTurnBuilder(7m:isIsoTs,parseIsoUtcTs,extractChatUrl,extractPromptSubs,convertSafeHtml,parseEventJsonCell,parseJsonCell)
- MirrorHygieneRepairer.py | 30.8K 647L | ✓test; cls:MirrorHygieneRepairer(11m:clearTurnCache,captureSlotMap,dedupKeepSlots,archivedTurnNums,hudTurnStatus,stripChipLines,restoreDunders,detectSlotShifts,+3)
- ProvenanceStore.py | 26.2K 703L | ✓test; cls:ProvenanceStore(10m:cleanChatId,provPath,intrinsicFlags,buildSnapshot,recomputeSlot,loadProv,recordTurns,recordChat,+2)

## qs/lib/python/mxy/qs/takeout/gmail (9 files, 121.7K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- EmailClassifier.py | 15.4K 414L | ✓test; cls:EmailClassifier(8m:extractAddrs,normOwnerEmails,isBulk,isTransactional,classify,buildExchanges,enrichThread,summarizeTiers)
- GmailCli.py | 13.9K 345L | ✓test; cls:GmailCli(6m:resolveAccount,formatIngest,formatStatus,formatThread,configureParser,runCli)
- GmailStream.py | 16.1K 427L | ✓test; cls:GmailStream(8m:tier1Store,threadStore,mailDir,discoverTargets,getRaw,splitRaw,cleanRaw,ingest)
- MboxStreamer.py | 12.2K 340L | ✓test; cls:MboxStreamer(11m:isFromSep,unescapeMboxrd,escapeMboxrd,decodeHeader,parseLabels,parseDate,shouldSkip,parseHeaders,+3)
- MimeExtractor.py | 16.2K 417L | ✓test; cls:MimeExtractor(6m:hasCasStub,isExtractable,collectParts,extractText,extractMessage,restoreMessage)
- QuoteStripper.py | 11.0K 321L | ✓test; cls:QuoteStripper(6m:isQuoteLine,isMobileSig,isAttribution,isFooterMarker,stripFooter,splitDiscourse)
- ThreadStore.py | 19.2K 507L | ✓test; cls:ThreadStore(11m:threadsDir,daysDir,indexPath,threadPath,resolveThreadId,messageToEvent,loadThread,iterThreads,+3)
- Tier1Store.py | 15.1K 394L | ✓test; cls:Tier1Store(8m:manifestPathFor,unitSha256,buildUnit,compactMbox,verifyParity,iterManifest,reconstructMbox,stats)

## qs/lib/python/mxy/qs/takeout/myactivity (8 files, 93.3K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- ActivityNormalizer.py | 17.3K 389L | ✓test; cls:ActivityNormalizer(9m:parseTimestamp,splitAction,extractDomain,extractHtmlFields,twinKey,normalizeCell,areTwins,mergeTwin,+1)
- MyActivityCli.py | 11.5K 216L | ✓test; cls:MyActivityCli(7m:formatIngest,formatStats,formatProducts,formatSearch,formatReconstruct,configureParser,runCli)
- MyActivityStream.py | 13.0K 365L | ✓test; cls:MyActivityStream(9m:tier1Store,timelineStore,discoverTargets,getRaw,splitRaw,cleanRaw,ingest,search,+1)
- ProductSubdirScanner.py | 7.7K 226L | ✓test; cls:ProductSubdirScanner(7m:isExcluded,slugFor,isSidecar,scanProductDir,scanMyActivity,scanSnapshot,scanAccount)
- SidecarArchiver.py | 8.4K 240L | ✓test; cls:SidecarArchiver(5m:listSidecars,ensureGateway,archiveFile,archiveProductDir,resolveBlob)
- Tier1Store.py | 16.5K 405L | ✓test; cls:Tier1Store(11m:productCasDir,productStore,productDetector,manifestPathFor,compactProduct,verifyParity,iterManifest,iterProductUnits,+3)
- TimelineStore.py | 16.3K 380L | ✓test; cls:TimelineStore(7m:recordToEvent,eventToRecord,upsertRecords,rebuildIndex,stats,listProducts,search)

## qs/lib/python/mxy/qs/takeout/tier1 (7 files, 98.4K)
- __init__.py | 2.7K 77L | cls:_ExportModule(0m)
- AtomicUnitStore.py | 10.5K 282L | ✓test; cls:AtomicUnitStore(10m:unitsDir,legacyPath,unitPath,loadLegacyMap,hasUnit,putUnit,putBatch,getUnit,+2)
- MutationDetector.py | 25.0K 644L | ✓test; cls:MutationDetector(9m:indexPath,mutationsPath,extractIdentity,observe,observeBatch,saveIndex,loadMutations,lookupLogical,+1)
- SeekablePackShard.py | 15.4K 385L | ✓test; cls:SeekablePackShard(10m:indexPath,packsDir,hasSha,lookupSha,putRecord,putBatch,readFrame,readBySha,+2)
- SnapshotManifestStore.py | 9.4K 261L | ✓test; cls:SnapshotManifestStore(7m:buildPayload,writeManifest,readManifest,verifyParity,markRawDeleted,computeDelta,iterCells)
- TakeoutReconstructor.py | 14.9K 408L | ✓test; cls:TakeoutReconstructor(7m:cellToJsonItem,cellToHtmlCard,streamToWriter,reconstruct,resolveManifest,configureParser,runCli)
- Tier1Migrator.py | 20.5K 541L | ✓test; cls:Tier1Migrator(6m:discoverTargets,migrateLegacy,migrateSnapshot,migrateAll,configureParser,runCli)

## qs/lib/python/mxy/qs/web (6 files, 94.2K)
- __init__.py | 307B 11L
- ActionRunner.py | 9.8K 257L | ✓test; cls:ActionRunner(6m:defaultSpecs,registerDefaults,normPrincipal,listActions,runInProcess,execute)
- DataService.py | 26.2K 688L | ✓test; cls:DataService(15m:isAuthRoot,requireRoot,allowedTiers,stageArtifacts,queryMemories,upsertMemory,archiveMemory,twinView,+7)
- OverviewBuilder.py | 19.1K 532L | ✓test; cls:OverviewBuilder(5m:resolveSources,loadProvMap,loadThinkingMap,collectDailyVol,buildOverview)
- WebCli.py | 9.6K 284L | ✓test; cls:WebCli(4m:defaultPort,buildParser,createHttpServer,runCli)
- WebServer.py | 29.1K 690L | ✓test; cls:WebServer(10m:defaultPolicy,validateLocalBind,issueToken,authRequest,execAction,dispatch,defaultPort,createHttpServer,+2)

## qs/tests/fixtures/takeout/contacts (4 files, 2.0K)
- all_contacts.vcf | 535B bin
- empty.vcf | 74B bin
- family.vcf | 125B bin
- tree_manifest.json | 1.3K 52L | json:dict(schema_version,snapshot_id,account,+2)

## qs/tests/python/mxy/qs (8 files, 67.0K)
- __init__.py | 498B 15L
- TestPathMigrator.py | 8.3K 198L | cli; cls:_V1Paths(0m),_V2Paths(0m),+1
- TestPaths.py | 11.6K 267L | cli; cls:TestPaths(12m)
- TestProviderSpec.py | 6.6K 164L | cli; cls:TestProviderSpec(6m)
- TestQsStyleAudit.py | 18.7K 431L | cli; cls:TestQsStyleAudit(8m)
- TestShimCleaner.py | 7.2K 145L | cli; cls:TestShimCleaner(6m)
- TestStream.py | 8.4K 203L | cli; cls:_CamelStream(3m),_LegacySnakeStream(3m),+3
- TestWorkspacePaths.py | 5.7K 148L | cli; cls:TestWorkspacePaths(4m)

## qs/tests/python/mxy/qs/cli (6 files, 58.0K)
- TestChatCmd.py | 14.1K 321L | cli; cls:TestChatCmd(12m)
- TestMaintCmd.py | 10.1K 245L | cli; cls:TestMaintCmd(9m)
- TestMemoryQuotaCmd.py | 5.5K 137L | cli; cls:TestMemoryQuotaCmd(6m)
- TestQsCli.py | 6.9K 174L | cli; cls:TestQsCli(7m)
- TestStreamCmd.py | 11.8K 288L | cli; cls:TestStreamCmd(11m)
- TestStreamRegistry.py | 9.5K 218L | cli; cls:TestStreamRegistry(10m)

## qs/tests/python/mxy/qs/daily (3 files, 26.7K)
- TestDailyHtmlRenderer.py | 8.4K 201L | cli; cls:TestDailyHtmlRenderer(9m)
- TestDailyTimelineCli.py | 8.6K 204L | cli; cls:TestDailyTimelineCli(8m)
- TestDayTimelineLoader.py | 9.7K 244L | cli; cls:TestDayTimelineLoader(7m)

## qs/tests/python/mxy/qs/diary (5 files, 22.7K)
- TestDiaryCli.py | 5.6K 143L | cli; cls:TestDiaryCli(3m)
- TestDiaryContextLoader.py | 5.7K 131L | cli; cls:TestDiaryContextLoader(5m)
- TestDiarySession.py | 3.7K 99L | cli; cls:TestDiarySession(2m)
- TestDiaryStore.py | 3.6K 92L | cli; cls:TestDiaryStore(2m)
- TestLanEndpointGuard.py | 4.1K 117L | cli; cls:TestLanEndpointGuard(6m)

## qs/tests/python/mxy/qs/memory (4 files, 51.9K)
- TestMemoryHarvester.py | 13.5K 306L | cli; cls:TestMemoryHarvester(7m)
- TestMemoryRenderer.py | 11.6K 283L | cli; cls:TestMemoryRenderer(6m)
- TestMemoryStore.py | 17.5K 436L | cli; cls:TestMemoryStore(8m)
- TestTwinCompiler.py | 9.3K 243L | cli; cls:TestTwinCompiler(4m)

## qs/tests/python/mxy/qs/privacy (2 files, 19.7K)
- TestPrivacyAuditor.py | 6.3K 160L | cli; cls:TestPrivacyAuditor(4m)
- TestSensitivityClassifier.py | 13.5K 302L | cli; cls:TestSensitivityClassifier(16m)

## qs/tests/python/mxy/qs/proto (7 files, 55.4K)
- TestDayLedgerAdapter.py | 6.1K 148L | cli; cls:TestDayLedgerAdapter(8m)
- TestEntryCodec.py | 9.5K 246L | cli; cls:TestEntryCodec(13m)
- TestEventFrameStore.py | 5.8K 150L | cli; cls:TestEventFrameStore(5m)
- TestEventSchema.py | 11.4K 270L | cli; cls:TestEventSchema(15m)
- TestEventWireCodec.py | 7.1K 181L | cli; cls:TestEventWireCodec(12m)
- TestFrameCodec.py | 5.3K 129L | cli; cls:TestFrameCodec(8m)
- TestProtoCli.py | 10.0K 245L | cli; cls:TestProtoCli(9m)

## qs/tests/python/mxy/qs/streams (5 files, 46.6K)
- TestBaseStreamCli.py | 6.2K 153L | cli; cls:_HostOnlyCli(0m),TestBaseStreamCli(8m)
- TestBaseTier1Store.py | 9.2K 227L | cli; cls:_SampleTier1(0m),TestBaseTier1Store(7m)
- TestBaseTimelineStore.py | 4.6K 117L | cli; cls:_SampleTimeline(0m),TestBaseTimelineStore(4m)
- TestHostLayout.py | 14.5K 334L | cli; cls:TestHostLayout(17m)
- TestHostStream.py | 12.2K 311L | cli; cls:_DemoTier1(0m),_DemoTimeline(2m),+2

## qs/tests/python/mxy/qs/streams/bash (7 files, 69.7K)
- TestBashCli.py | 9.1K 231L | cli; cls:TestBashCli(5m)
- TestBashStream.py | 10.2K 221L | cli; cls:TestBashStream(7m)
- TestCommandClassifier.py | 3.5K 86L | cli; cls:TestCommandClassifier(7m)
- TestHistoryParser.py | 14.8K 325L | cli; cls:TestHistoryParser(14m)
- TestSecretRedactor.py | 4.7K 109L | cli; cls:TestSecretRedactor(7m)
- TestTier1Store.py | 14.6K 315L | cli; cls:TestTier1Store(10m)
- TestTimelineStore.py | 12.8K 265L | cli; cls:TestTimelineStore(10m)

## qs/tests/python/mxy/qs/streams/chrome (7 files, 75.2K)
- TestChromeCli.py | 8.0K 211L | cli; cls:TestChromeCli(5m)
- TestChromeStream.py | 9.3K 215L | cli; cls:TestChromeStream(8m)
- TestDwellStitcher.py | 12.5K 266L | cli; cls:TestDwellStitcher(12m)
- TestHistoryReader.py | 10.5K 235L | cli; cls:TestHistoryReader(11m)
- TestTier1Store.py | 14.6K 336L | cli; cls:TestTier1Store(10m)
- TestTimelineStore.py | 11.1K 258L | cli; cls:TestTimelineStore(9m)
- TestUrlScrubber.py | 9.2K 227L | cli; cls:TestUrlScrubber(11m)

## qs/tests/python/mxy/qs/streams/dmarc (5 files, 43.1K)
- TestDmarcAlignmentAuditor.py | 6.3K 161L | cli; cls:TestDmarcAlignmentAuditor(9m)
- TestDmarcCli.py | 8.2K 213L | cli; cls:TestDmarcCli(6m)
- TestDmarcReportArchiver.py | 12.3K 304L | cli; cls:_FakeImapClient(1m),_FakeRawImapConn(3m),+1
- TestDmarcStream.py | 6.0K 147L | cli; cls:TestDmarcStream(4m)
- TestDmarcXmlParser.py | 10.3K 248L | cli; cls:TestDmarcXmlParser(12m)

## qs/tests/python/mxy/qs/streams/emacs (7 files, 83.7K)
- TestBufferScrubber.py | 9.7K 233L | cli; cls:TestBufferScrubber(14m)
- TestDwellSynthesizer.py | 13.8K 270L | cli; cls:TestDwellSynthesizer(12m)
- TestEmacsCli.py | 9.6K 244L | cli; cls:TestEmacsCli(5m)
- TestEmacsLogReader.py | 13.7K 305L | cli; cls:TestEmacsLogReader(14m)
- TestEmacsStream.py | 12.0K 252L | cli; cls:TestEmacsStream(8m)
- TestTier1Store.py | 14.2K 304L | cli; cls:TestTier1Store(10m)
- TestTimelineStore.py | 10.7K 212L | cli; cls:TestTimelineStore(9m)

## qs/tests/python/mxy/qs/streams/food (5 files, 33.7K)
- TestFoodCli.py | 7.9K 208L | cli; cls:TestFoodCli(7m)
- TestFoodExportReader.py | 6.5K 158L | cli; cls:TestFoodExportReader(8m)
- TestFoodStream.py | 6.1K 150L | cli; cls:TestFoodStream(5m)
- TestTier1Store.py | 7.9K 191L | cli; cls:TestTier1Store(7m)
- TestTimelineStore.py | 5.4K 134L | cli; cls:TestTimelineStore(5m)

## qs/tests/python/mxy/qs/streams/hostmon (5 files, 53.2K)
- TestEpisodeReader.py | 8.2K 197L | cli; cls:TestEpisodeReader(8m)
- TestHostmonCli.py | 13.4K 328L | cli; cls:TestHostmonCli(10m)
- TestHostmonStream.py | 11.6K 292L | cli; cls:TestHostmonStream(8m)
- TestTier1Store.py | 9.7K 242L | cli; cls:TestTier1Store(7m)
- TestTimelineStore.py | 10.2K 251L | cli; cls:TestTimelineStore(6m)

## qs/tests/python/mxy/qs/streams/journal (5 files, 30.0K)
- TestJournalCli.py | 6.9K 181L | cli; cls:TestJournalCli(7m)
- TestJournalStream.py | 5.3K 128L | cli; cls:TestJournalStream(5m)
- TestOrgDayParser.py | 6.7K 169L | cli; cls:TestOrgDayParser(9m)
- TestTier1Store.py | 5.5K 134L | cli; cls:TestTier1Store(6m)
- TestTimelineStore.py | 5.7K 139L | cli; cls:TestTimelineStore(5m)

## qs/tests/python/mxy/qs/streams/vlc (6 files, 61.7K)
- TestPlaybackSynthesizer.py | 8.6K 185L | cli; cls:TestPlaybackSynthesizer(9m)
- TestTier1Store.py | 11.1K 260L | cli; cls:TestTier1Store(10m)
- TestTimelineStore.py | 8.8K 198L | cli; cls:TestTimelineStore(7m)
- TestVlcCli.py | 10.1K 262L | cli; cls:TestVlcCli(7m)
- TestVlcLogReader.py | 12.3K 301L | cli; cls:TestVlcLogReader(17m)
- TestVlcStream.py | 10.8K 256L | cli; cls:TestVlcStream(8m)

## qs/tests/python/mxy/qs/takeout (12 files, 93.9K)
- __init__.py | 593B 16L
- TestAcquisitionGuide.py | 3.4K 90L | cli; cls:TestAcquisitionGuide(4m)
- TestActivityCell.py | 5.5K 168L | cli; cls:TestActivityCell(5m)
- TestArchiveImporter.py | 16.7K 411L | cli; cls:TestArchiveImporter(10m)
- TestAttachment.py | 4.7K 127L | cli; cls:TestAttachment(5m)
- TestHtmlConverter.py | 3.9K 107L | cli; cls:TestHtmlConverter(5m)
- TestHtmlReader.py | 9.5K 267L | cli; cls:TestHtmlReader(6m)
- TestJsonReader.py | 3.6K 103L | cli; cls:TestJsonReader(4m)
- TestProgressReporter.py | 14.6K 365L | cli; cls:_FlushTrackingBuffer(1m),TestProgressReporter(13m)
- TestStreamRouter.py | 14.7K 352L | cli; cls:TestStreamRouter(11m)
- TestTakeoutCatalog.py | 5.4K 123L | cli; cls:TestTakeoutCatalog(8m)
- TestTakeoutExtractor.py | 11.3K 248L | cli; cls:TestTakeoutExtractor(7m)

## qs/tests/python/mxy/qs/takeout/chrome (8 files, 73.0K)
- TestBookmarksHtmlParser.py | 7.4K 184L | cli; cls:TestBookmarksHtmlParser(7m)
- TestChromeHistoryStreamer.py | 8.8K 222L | cli; cls:TestChromeHistoryStreamer(8m)
- TestChromeMetaParser.py | 8.7K 214L | cli; cls:TestChromeMetaParser(10m)
- TestChromeTakeoutCli.py | 6.1K 157L | cli; cls:TestChromeTakeoutCli(6m)
- TestChromeTakeoutStream.py | 9.4K 221L | cli; cls:TestChromeTakeoutStream(8m)
- TestTier1Store.py | 14.0K 343L | cli; cls:TestTier1Store(12m)
- TestTimelineStore.py | 10.9K 256L | cli; cls:TestTimelineStore(10m)
- TestVisitUnifier.py | 7.8K 192L | cli; cls:TestVisitUnifier(6m)

## qs/tests/python/mxy/qs/takeout/contacts (8 files, 108.8K)
- TestContactMerger.py | 13.2K 327L | cls:TestContactMerger(15m)
- TestContactsCli.py | 13.7K 329L | cls:TestContactsCli(13m)
- TestContactsStream.py | 15.6K 330L | cls:TestContactsStream(11m)
- TestPersonDirectory.py | 12.9K 289L | cls:TestPersonDirectory(12m)
- TestSidecarArchiver.py | 12.4K 294L | cls:TestSidecarArchiver(11m)
- TestTier1Store.py | 19.2K 438L | cls:_FakeCasStore(1m),TestTier1Store(21m)
- TestTreeStore.py | 6.4K 147L | cls:TestTreeStore(6m)
- TestVcardParser.py | 15.4K 364L | cls:TestVcardParser(24m)

## qs/tests/python/mxy/qs/takeout/gchat (7 files, 62.4K)
- TestAttachmentArchiver.py | 8.2K 198L | cli; cls:TestAttachmentArchiver(8m)
- TestChatStreamer.py | 8.5K 214L | cli; cls:TestChatStreamer(9m)
- TestGchatCli.py | 9.5K 263L | cli; cls:TestGchatCli(7m)
- TestGchatStream.py | 8.9K 209L | cli; cls:TestGchatStream(8m)
- TestThreadStitcher.py | 6.6K 165L | cli; cls:TestThreadStitcher(8m)
- TestThreadStore.py | 9.0K 216L | cli; cls:TestThreadStore(7m)
- TestTier1Store.py | 11.8K 275L | cli; cls:TestTier1Store(9m)

## qs/tests/python/mxy/qs/takeout/gemini (9 files, 154.8K)
- __init__.py | 616B 16L
- TestChat.py | 14.9K 389L | cli; cls:TestChat(10m)
- TestChatCatalogHeaderCache.py | 16.7K 382L | cli; cls:TestChatCatalogHeaderCache(11m)
- TestChatDigestBundler.py | 16.7K 436L | cli; cls:TestChatDigestBundler(7m)
- TestCorpusBatchManifestBuilder.py | 30.4K 647L | cli; cls:TestCorpusBatchManifestBuilder(14m)
- TestCorpusSprintPacker.py | 25.3K 585L | cli; cls:TestCorpusSprintPacker(10m)
- TestCorpusWavePreflight.py | 21.4K 540L | cli; cls:TestCorpusWavePreflight(9m)
- TestGeminiChatMirrorStore.py | 24.4K 544L | cli; cls:TestGeminiChatMirrorStore(13m)
- TestPrompt.py | 4.5K 119L | cli; cls:TestPrompt(5m)

## qs/tests/python/mxy/qs/takeout/gemini/catalog (10 files, 111.2K)
- TestArchetypeClassifier.py | 6.3K 159L | cli; cls:TestArchetypeClassifier(2m)
- TestChatCatalog.py | 12.7K 291L | cli; cls:TestChatCatalog(7m)
- TestChatSearcher.py | 11.1K 255L | cli; cls:TestChatSearcher(4m)
- TestChatSelector.py | 8.9K 214L | cli; cls:TestChatSelector(4m)
- TestHeaderCache.py | 13.7K 327L | cli; cls:TestHeaderCache(6m)
- TestIndexCompiler.py | 15.8K 354L | cli; cls:TestIndexCompiler(5m)
- TestProvenanceReporter.py | 12.8K 307L | cli; cls:TestProvenanceReporter(4m)
- TestRawHeaderExtractor.py | 7.9K 197L | cli; cls:TestRawHeaderExtractor(4m)
- TestTitleAuditor.py | 15.3K 344L | cli; cls:TestTitleAuditor(6m)
- TestTitleNormalizer.py | 6.7K 181L | cli; cls:TestTitleNormalizer(5m)

## qs/tests/python/mxy/qs/takeout/gemini/corpus (7 files, 100.6K)
- TestEpochArchiver.py | 11.6K 247L | cli; cls:TestEpochArchiver(8m)
- TestLegacyMigrator.py | 8.5K 183L | cli; cls:TestLegacyMigrator(6m)
- TestManifestBuilder.py | 14.0K 355L | cli; cls:TestManifestBuilder(9m)
- TestMegaChatSplitter.py | 7.6K 186L | cli; cls:TestMegaChatSplitter(4m)
- TestSprintPacker.py | 20.9K 503L | cli; cls:TestSprintPacker(10m)
- TestStrategyChatExporter.py | 14.7K 355L | cli; cls:TestStrategyChatExporter(7m)
- TestWavePreflight.py | 23.3K 581L | cli; cls:TestWavePreflight(16m)

## qs/tests/python/mxy/qs/takeout/gemini/digest (12 files, 194.2K)
- TestChatHtmlRenderer.py | 8.8K 219L | cli; cls:TestChatHtmlRenderer(7m)
- TestDigestBundler.py | 9.5K 252L | cli; cls:TestDigestBundler(5m)
- TestFailureDigestor.py | 19.7K 393L | cli; cls:TestFailureDigestor(10m)
- TestFailureDigestorSlim.py | 8.9K 220L | cls:TestFailureDigestorSlim(6m)
- TestForensicPacker.py | 34.0K 690L | cli; cls:TestForensicPacker(17m)
- TestProseStubber.py | 8.0K 205L | cli; cls:TestProseStubber(5m)
- TestSprintAuditWaveExporter.py | 26.0K 573L | cli; cls:TestSprintAuditWaveExporter(12m)
- TestSprintEpisodeLedger.py | 24.7K 516L | cli; cls:TestSprintEpisodeLedger(10m)
- TestThrashDetector.py | 18.0K 418L | cli; cls:TestThrashDetector(8m)
- TestThrashEraScorer.py | 9.3K 216L | cli; cls:TestThrashEraScorer(5m)
- TestTierAuditAnalyzer.py | 16.1K 346L | cli; cls:TestTierAuditAnalyzer(9m)
- TestTranscriptExporter.py | 11.3K 269L | cli; cls:TestTranscriptExporter(6m)

## qs/tests/python/mxy/qs/takeout/gemini/model (7 files, 77.7K)
- TestChat.py | 15.2K 410L | cli; cls:TestChat(8m)
- TestChatMerger.py | 5.4K 139L | cli; cls:TestChatMerger(3m)
- TestPrompt.py | 4.3K 111L | cli; cls:TestPrompt(3m)
- TestResponse.py | 7.7K 189L | cli; cls:TestResponse(4m)
- TestThinkingTokenCalibrator.py | 9.8K 230L | cli; cls:TestThinkingTokenCalibrator(7m)
- TestTurn.py | 24.8K 638L | cli; cls:TestTurn(20m)
- TestTurnMergePolicy.py | 10.6K 273L | cli; cls:TestTurnMergePolicy(8m)

## qs/tests/python/mxy/qs/takeout/gemini/quota (11 files, 150.5K)
- TestChatInspector.py | 17.2K 420L | cli; cls:TestChatInspector(10m)
- TestCostCalibrator.py | 13.5K 338L | cli; cls:TestCostCalibrator(12m)
- TestImpactParser.py | 6.4K 171L | cli; cls:TestImpactParser(8m)
- TestQuotaFormatter.py | 11.1K 287L | cli; cls:TestQuotaFormatter(7m)
- TestQuotaGraphRenderer.py | 15.3K 390L | cli; cls:TestQuotaGraphRenderer(9m)
- TestQuotaReporter.py | 22.1K 566L | cli; cls:TestQuotaReporter(10m)
- TestQuotaSeriesBuilder.py | 6.4K 165L | cli; cls:TestQuotaSeriesBuilder(6m)
- TestSprintQuotaCalibrator.py | 16.7K 392L | cli; cls:TestSprintQuotaCalibrator(9m)
- TestTurnExtractor.py | 12.8K 326L | cli; cls:TestTurnExtractor(10m)
- TestWeeklyGlidepathCalculator.py | 11.2K 273L | cli; cls:TestWeeklyGlidepathCalculator(10m)
- TestWorkImpactScorer.py | 17.8K 434L | cli; cls:TestWorkImpactScorer(9m)

## qs/tests/python/mxy/qs/takeout/gemini/store (9 files, 145.2K)
- TestActivityParser.py | 9.7K 240L | cli; cls:TestActivityParser(6m)
- TestChatMirrorStore.py | 19.6K 390L | cli; cls:TestChatMirrorStore(13m)
- TestChatSyncAuditor.py | 33.0K 619L | cli; cls:TestChatSyncAuditor(17m)
- TestDateShadowHealer.py | 16.3K 375L | cli; cls:TestDateShadowHealer(13m)
- TestGeminiStream.py | 8.3K 209L | cli; cls:TestGeminiStream(4m)
- TestIntermediaryStore.py | 9.3K 228L | cli; cls:TestIntermediaryStore(6m)
- TestJsonTurnBuilder.py | 5.3K 142L | cli; cls:TestJsonTurnBuilder(3m)
- TestMirrorHygieneRepairer.py | 34.1K 669L | cli; cls:TestMirrorHygieneRepairer(16m)
- TestProvenanceStore.py | 9.6K 255L | cli; cls:TestProvenanceStore(5m)

## qs/tests/python/mxy/qs/takeout/gmail (8 files, 71.8K)
- TestEmailClassifier.py | 10.5K 269L | cli; cls:TestEmailClassifier(11m)
- TestGmailCli.py | 8.2K 228L | cli; cls:TestGmailCli(6m)
- TestGmailStream.py | 10.1K 237L | cli; cls:TestGmailStream(9m)
- TestMboxStreamer.py | 8.5K 209L | cli; cls:TestMboxStreamer(12m)
- TestMimeExtractor.py | 9.1K 226L | cli; cls:TestMimeExtractor(9m)
- TestQuoteStripper.py | 6.6K 161L | cli; cls:TestQuoteStripper(9m)
- TestThreadStore.py | 7.9K 189L | cli; cls:TestThreadStore(7m)
- TestTier1Store.py | 10.8K 264L | cli; cls:TestTier1Store(9m)

## qs/tests/python/mxy/qs/takeout/myactivity (7 files, 59.8K)
- TestActivityNormalizer.py | 10.2K 199L | cli; cls:TestActivityNormalizer(11m)
- TestMyActivityCli.py | 4.5K 111L | cli; cls:TestMyActivityCli(4m)
- TestMyActivityStream.py | 6.6K 151L | cli; cls:TestMyActivityStream(6m)
- TestProductSubdirScanner.py | 7.9K 156L | cli; cls:TestProductSubdirScanner(10m)
- TestSidecarArchiver.py | 7.3K 169L | cli; cls:TestSidecarArchiver(7m)
- TestTier1Store.py | 12.5K 241L | cli; cls:TestTier1Store(11m)
- TestTimelineStore.py | 10.9K 232L | cli; cls:TestTimelineStore(9m)

## qs/tests/python/mxy/qs/takeout/tier1 (6 files, 56.8K)
- TestAtomicUnitStore.py | 7.0K 181L | cli; cls:TestAtomicUnitStore(7m)
- TestMutationDetector.py | 9.1K 229L | cli; cls:TestMutationDetector(7m)
- TestSeekablePackShard.py | 10.6K 273L | cli; cls:TestSeekablePackShard(8m)
- TestSnapshotManifestStore.py | 9.7K 226L | cli; cls:TestSnapshotManifestStore(8m)
- TestTakeoutReconstructor.py | 10.3K 249L | cli; cls:TestTakeoutReconstructor(7m)
- TestTier1Migrator.py | 10.1K 247L | cli; cls:TestTier1Migrator(7m)

## qs/tests/python/mxy/qs/web (5 files, 48.4K)
- TestActionRunner.py | 6.8K 192L | cli; cls:TestActionRunner(4m)
- TestDataService.py | 12.5K 327L | cli; cls:TestDataService(7m)
- TestOverviewBuilder.py | 8.1K 199L | cli; cls:TestOverviewBuilder(4m)
- TestWebCli.py | 5.4K 143L | cli; cls:TestWebCli(5m)
- TestWebServer.py | 15.7K 414L | cli; cls:TestWebServer(6m)

## qs/web (4 files, 49.5K)
- app.js | 18.7K 479L
- chat_inspector.js | 18.2K 415L | fn:mountChatInspector,loadChatOverview,inspectChatInPortal
- index.html | 6.8K 163L
- styles.css | 5.8K 380L
