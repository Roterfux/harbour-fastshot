// FastShot - SPDX-License-Identifier: GPL-3.0-or-later
// A tiny C interface to the openh264 encoder for Python ctypes (0.4.0-57): the phone's
// hardware encoder only takes frames from the camera's recording output, which fails.
// I420 in, H.264 Annex B access units out.
#include <codec_api.h>
#include <cstring>

struct Fsh {
    ISVCEncoder *enc;
    int w, h;
};

extern "C" {

void *fsh_open(int w, int h, int fps, int bitrate, int threads)
{
    ISVCEncoder *enc = nullptr;
    if (WelsCreateSVCEncoder(&enc) != 0 || !enc) return nullptr;
    SEncParamExt p;
    enc->GetDefaultParams(&p);
    p.iUsageType = CAMERA_VIDEO_REAL_TIME;
    p.iPicWidth = w;
    p.iPicHeight = h;
    p.iTargetBitrate = bitrate;
    p.iMaxBitrate = bitrate * 2;
    p.iRCMode = RC_BITRATE_MODE;
    p.fMaxFrameRate = float(fps);
    p.iTemporalLayerNum = 1;
    p.iSpatialLayerNum = 1;
    p.bEnableFrameSkip = true;           // too slow for a frame: skip it, keep the time
    p.uiIntraPeriod = (unsigned int)(fps * 2);
    p.eSpsPpsIdStrategy = CONSTANT_ID;
    p.bPrefixNalAddingCtrl = false;
    p.iEntropyCodingModeFlag = 0;        // CAVLC: cheaper on the CPU
    p.iMultipleThreadIdc = threads;
    p.iComplexityMode = LOW_COMPLEXITY;
    p.bEnableDenoise = false;
    p.bEnableBackgroundDetection = false;
    p.bEnableAdaptiveQuant = false;
    p.bEnableLongTermReference = false;
    p.iLoopFilterDisableIdc = 0;
    SSpatialLayerConfig &l = p.sSpatialLayers[0];
    l.iVideoWidth = w;
    l.iVideoHeight = h;
    l.fFrameRate = float(fps);
    l.iSpatialBitrate = p.iTargetBitrate;
    l.iMaxSpatialBitrate = p.iMaxBitrate;
    l.uiProfileIdc = PRO_BASELINE;
    l.uiLevelIdc = LEVEL_5_0;
    if (threads > 1) {                   // one slice per thread: the slices encode in parallel
        l.sSliceArgument.uiSliceMode = SM_FIXEDSLCNUM_SLICE;
        l.sSliceArgument.uiSliceNum = (unsigned int)threads;
    } else {
        l.sSliceArgument.uiSliceMode = SM_SINGLE_SLICE;
    }
    if (enc->InitializeExt(&p) != 0) {
        WelsDestroySVCEncoder(enc);
        return nullptr;
    }
    int fmt = videoFormatI420;
    enc->SetOption(ENCODER_OPTION_DATAFORMAT, &fmt);
    Fsh *f = new Fsh;
    f->enc = enc;
    f->w = w;
    f->h = h;
    return f;
}

// One I420 frame (planes back to back, strides w and w/2). Returns the bytes written to out,
// 0 for a skipped frame, -1 on an error, -2 when out is too small.
int fsh_encode(void *handle, const unsigned char *i420, long long ms, int key,
               unsigned char *out, int cap)
{
    Fsh *f = static_cast<Fsh *>(handle);
    if (!f) return -1;
    SSourcePicture pic;
    std::memset(&pic, 0, sizeof(pic));
    pic.iColorFormat = videoFormatI420;
    pic.iPicWidth = f->w;
    pic.iPicHeight = f->h;
    pic.iStride[0] = f->w;
    pic.iStride[1] = pic.iStride[2] = f->w / 2;
    pic.pData[0] = const_cast<unsigned char *>(i420);
    pic.pData[1] = pic.pData[0] + f->w * f->h;
    pic.pData[2] = pic.pData[1] + (f->w / 2) * (f->h / 2);
    pic.uiTimeStamp = ms;
    if (key) f->enc->ForceIntraFrame(true);
    SFrameBSInfo info;
    std::memset(&info, 0, sizeof(info));
    if (f->enc->EncodeFrame(&pic, &info) != cmResultSuccess) return -1;
    if (info.eFrameType == videoFrameTypeSkip) return 0;
    int n = 0;
    for (int i = 0; i < info.iLayerNum; ++i) {
        const SLayerBSInfo &layer = info.sLayerInfo[i];
        int len = 0;
        for (int k = 0; k < layer.iNalCount; ++k) len += layer.pNalLengthInByte[k];
        if (n + len > cap) return -2;
        std::memcpy(out + n, layer.pBsBuf, len);
        n += len;
    }
    return n;
}

void fsh_close(void *handle)
{
    Fsh *f = static_cast<Fsh *>(handle);
    if (!f) return;
    f->enc->Uninitialize();
    WelsDestroySVCEncoder(f->enc);
    delete f;
}

}
