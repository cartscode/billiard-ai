"""Distinguish solid yellow from striped yellow on native-resolution BGR crops."""
import cv2
import numpy as np
import torch
from torch import nn


def crop(frame, x, y):
    side = max(8, round(frame.shape[1] / 48))
    tile = cv2.getRectSubPix(frame, (side, side), (float(x) - .5, float(y) - .5))
    return cv2.resize(tile, (40, 40))


def tensor(tiles, device):
    return torch.as_tensor(np.stack(tiles), device=device).permute(0, 3, 1, 2).float() / 255


def network():
    layers = []
    channels = 3
    for width in (16, 32, 48):
        layers.extend([nn.Conv2d(channels, width, 3, padding=1, bias=False),
                       nn.BatchNorm2d(width), nn.ReLU(), nn.MaxPool2d(2)])
        channels = width
    return nn.Sequential(*layers, nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(channels, 2))
