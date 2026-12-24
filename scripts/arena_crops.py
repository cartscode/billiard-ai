"""Small jersey and posture network for the two Sharks kits."""
import cv2
import numpy as np
import torch
from torch import nn


def tiles(images):
    return torch.from_numpy(np.stack([
        cv2.resize(c, (80, 96), interpolation=cv2.INTER_AREA) for c in images
    ])).permute(0, 3, 1, 2).float() / 255


class CropNet(nn.Module):
    def __init__(self):
        super().__init__()
        layers = []
        prev = 6
        for width in (16, 32, 48, 64):
            layers.extend([nn.Conv2d(prev, width, 3, stride=2, padding=1, bias=False),
                           nn.BatchNorm2d(width), nn.SiLU(),
                           nn.Conv2d(width, width, 3, padding=1, bias=False),
                           nn.BatchNorm2d(width), nn.SiLU()])
            prev = width
        self.layers = nn.Sequential(*layers)
        self.head = nn.Sequential(nn.Dropout(.2), nn.Linear(64*5, 5))

    def forward(self, x):
        # Preserve hue cues under uneven illumination.
        x = x.sqrt()
        chroma = x - x.mean(1, keepdim=True)
        features = self.layers(torch.cat((x*3-1.5, chroma*10), 1))
        spatial = nn.functional.adaptive_avg_pool2d(features, 2).flatten(1)
        return self.head(torch.cat((features.mean((2, 3)), spatial), 1))

    def scores(self, x):
        output = (self(x) + self(x.flip(3))) / 2
        return output[:, :3].softmax(1), output[:, 3:].softmax(1)[:, 1]
