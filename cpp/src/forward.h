// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Forward declarations of every class, struct and enum class of the library (cpp-style-guide.md 3.4 section 6.1; task 0089 A.4), in namespace modem,
// in alphabetical order (case-insensitive; ties by the plain character order); templates with their parameter list, enums with their underlying type.
// After the list, the tags and aliases of the closed integer types (style guide 3.8 section 5.11, task 0095 D). Nothing else: other type aliases
// and nested types are not listed, third-party types (PFFFT_Setup) neither. A header includes
// this file where the name of a type is enough and the full header only where it needs the complete type; no other file forward-declares a library
// type. tests/test_cpp_forward_h.py keeps the list complete.
#ifndef MODEM_FORWARD_H
#define MODEM_FORWARD_H

#include <cstdint>

namespace modem {

struct AckCandidate;
struct AckDecision;
struct AckRequest;
class AckRequestQueue;
struct AckSentEvent;
enum class AckStatus : uint8_t;
struct AckTiming;
struct AdaptiveTrack;
enum class AlsaDirection : uint8_t;
struct AlsaOs;
class AlsaStream;
struct AlsaStreamConfig;
struct AlsaStreamParams;
class AnswerTable;
class Blanker;
struct BlankerOutput;
struct BlankerStats;
struct BlankEvent;
template <typename T> class Buffer;
struct BurstBits;
class BurstBuilder;
struct BurstInfo;
class BurstQueue;
struct BurstReceivedEvent;
struct BurstRender;
struct BurstRenderState;
struct BurstResult;
class BurstSearch;
class BurstTransceiver;
struct Callsign;
class ClockGrid;
struct ClockGridBurst;
struct ClockGridMargins;
struct ClockGridResult;
enum class ClockGridStatus : uint8_t;
struct CodewordDecode;
class CodewordEncoder;
struct CodewordTrace;
struct CounterTimeMap;
struct CounterTimeMapCell;
class DcRemover;
struct DcStats;
class Decimator;
struct DecodeJob;
struct DecodeModel;
struct DecodePublished;
class DecodeQueue;
struct DecodeQueueConfig;
enum class DecodeServiceStatus : uint8_t;
class DecodeWorker;
struct DecodeWorkerConfig;
struct DecodeWorkerStats;
struct DemodDiagnostics;
enum class DemodStatus : uint8_t;
class Demodulator;
struct DetectResult;
struct EqFit;
struct EqPress;
struct EqSelection;
enum class EqStatus : uint8_t;
class Error;
enum class ErrorCode : uint16_t;
struct ErrorEvent;
template <typename T> class ErrorOr;
struct Event;
enum class EventClass : uint8_t;
enum class EventKind : uint8_t;
class EventProducerRings;
class EventQueue;
struct EventQueueConfig;
struct EventsLostEvent;
struct ExchangeAction;
enum class ExchangeCancel : uint8_t;
struct ExchangeDoneEvent;
struct ExchangeJob;
struct ExchangeLinks;
struct ExchangeOutcome;
class ExchangeSender;
enum class ExchangeStatus : uint8_t;
enum class ExchangeStep : uint8_t;
class Fft;
class FftBank;
struct FftTables;
class FloorTracker;
class FrontEnd;
enum class FrontEndAction : uint8_t;
enum class FrontEndBackend : uint8_t;
struct FrontEndOs;
struct FrontEndRecord;
struct FrontEndRunResult;
struct FrontEndStats;
struct FrontEndTiming;
class FusedFilter;
struct HatFrontEndConfig;
class HatPa;
class HatSpi;
struct Header;
class HeaderBlockDecoder;
class HeaderDecoder;
struct HeaderTrace;
struct HeaderTrack;
template <typename Tag, typename Rep> class Id;
struct IdleCounters;
struct IdleEdgeInfo;
class IdleGate;
enum class IdleGateKind : uint8_t;
class IdleSearch;
class Interleaver;
enum class IoBackend : uint8_t;
enum class IoServiceStatus : uint8_t;
struct LocalCall;
class MatchedFilter;
template <typename T> class Matrix;
template <typename T> class MatrixSpan;
template <typename T> class NonNull;
template <typename T> class Nullable;
template <typename T> class NullableOwnPtr;
template <typename T> class OwnPtr;
struct OwnTxMark;
class OwnTxMarkQueue;
enum class PaState : uint8_t;
class PayloadDecoder;
struct PayloadDecodeResult;
struct PayloadLayout;
struct PayloadSegment;
struct PayloadTrack;
struct PeriodResult;
enum class PeriodStatus : uint8_t;
class PilotTracker;
class PowerEdges;
enum class Producer : uint8_t;
struct PuncturePattern;
enum class RampShape : uint8_t;
struct Ranking;
class RateAdapter;
struct ReceivedAck;
class ReceivedAckQueue;
class Refiner;
struct RefineResult;
class ResultSlots;
class RunningMedian;
struct RxConfig;
struct RxPublished;
class RxRing;
class RxStage;
struct RxStats;
template <typename Clock> class SampleCount;
template <typename Clock> class SampleIndex;
class SampleIo;
struct SampleIoConfig;
class Scrambler;
struct SearchCandidate;
struct SearchCell;
template <typename T> class SeqlockCell;
struct Settings;
struct SettingsAppliedEvent;
struct SinrReport;
enum class SlotOrder : uint8_t;
enum class SlotPhase : uint8_t;
enum class SlotPhaseCheck : uint8_t;
struct SoftScale;
enum class SoftStatus : uint8_t;
struct SourceAddress;
enum class SourceAddressStatus : uint8_t;
template <typename T> class Span;
class SpscIndex;
enum class SsidStatus : uint8_t;
enum class StageId : int32_t;
class StageTimers;
enum class StatusCode : uint8_t;
struct StatusEvent;
struct StreamCounters;
enum class StreamFault : uint8_t;
struct StreamFaultEvent;
struct StreamFaultRecord;
enum class StreamOpenState : uint8_t;
class String;
struct StringBlock;
struct SubmitResult;
enum class SubmitStatus : uint8_t;
enum class ThreadClass : uint8_t;
struct ThreadPlacement;
struct TrackInfo;
struct TrackMargins;
struct TransceiverConfig;
struct TransceiverCounters;
enum class TransceiverMode : uint8_t;
enum class TransceiverState : uint8_t;
struct TransmissionLog;
struct TransmissionRecord;
class TxFrameEncoder;
struct TxJob;
enum class TxJobOutcome : uint8_t;
class TxJobQueue;
class TxPath;
struct TxPathConfig;
struct TxPathCounters;
enum class TxPlaceStatus : uint8_t;
struct TxPublished;
class TxRateAdapter;
class TxRing;
class V3bEqualizer;
struct V3bInput;
struct V3bResult;
enum class V3bStatus : uint8_t;
class ViterbiDecoder;
struct ViterbiTables;
struct WindowEdges;
struct WorkerParts;
struct WorkerPlacement;
enum class WorkerThread : uint8_t;
class WorkerThreads;

// The tags and aliases of the closed integer types (style guide 5.11, base/closed_types.h): the tags first (declared only, never defined), then
// the aliases, each block alphabetical.
struct AddressHashTag;
struct CoreClock;     // the RX chain's clock (226.4 kS/s)
struct DeviceClock;   // the I/O counter's clock (the device rate of the hardware profile)
struct SsidCodeTag;

using AddressHash = Id<AddressHashTag, uint16_t>;
using CoreSample = SampleIndex<CoreClock>;
using CoreSampleCount = SampleCount<CoreClock>;
using DeviceSample = SampleIndex<DeviceClock>;
using DeviceSampleCount = SampleCount<DeviceClock>;
using SsidCode = Id<SsidCodeTag, uint8_t>;

}  // namespace modem

#endif
