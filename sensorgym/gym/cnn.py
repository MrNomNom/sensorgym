"""Neural networks over a window of hint channels (PyTorch, CPU). A few thousand weights
each, so a little data trains them and a Raspberry Pi runs them.

* cnn: a small 1-D CNN after the presence-goose bench's 24 GHz one: two convolutions,
  mean and max over time, one dense layer. It finds shapes in time, wherever in the window.
* gru: a recurrent network that reads the window in order, for things that happen in
  phases (a wash cycle, a cooking routine).

Augmentation so a little data goes further and the network does not learn the exact
numbers of a few teach sessions: a time warp (the same thing happening a little
faster or slower), a shift of a step or two, and a little noise.

shortcut: one seed and a fixed cosine schedule, no early stopping (the bench picked the
best of three seeds, stopping on held-back half hours); add that if results vary run to run.
"""

import random

import torch
from torch import nn

F1, K1, F2, K2 = 16, 5, 16, 5
MIN_STEPS = 16                    # a window shorter than this is too short for two convolutions
EPOCHS, MIN_UPDATES, MAX_EPOCHS, BATCH, LR = 40, 800, 400, 64, 3e-3
WARP_MIN, SHIFT, NOISE = 0.85, 2, 0.02
SEED = 7


class Net(nn.Module):
    def __init__(self, channels, n_classes):
        super().__init__()
        self.conv1 = nn.Conv1d(channels, F1, K1)
        self.conv2 = nn.Conv1d(F1, F2, K2)
        self.fc = nn.Linear(2 * F2, n_classes)

    def forward(self, x):
        x = torch.nn.functional.max_pool1d(torch.relu(self.conv1(x)), 2)
        x = torch.relu(self.conv2(x))
        return self.fc(torch.cat([x.mean(2), x.amax(2)], 1))


class Gru(nn.Module):
    def __init__(self, channels, n_classes, hidden=32):
        super().__init__()
        self.gru = nn.GRU(channels, hidden, batch_first=True)
        self.fc = nn.Linear(hidden, n_classes)

    def forward(self, x):
        _, h = self.gru(x.transpose(1, 2))
        return self.fc(h[-1])


ARCH = {"cnn": Net, "gru": Gru}


def augment(x, g):
    n, c, steps = x.shape
    length = int(steps * (WARP_MIN + (1 - WARP_MIN) * torch.rand(1, generator=g)))
    if length < steps:
        start = int(torch.randint(0, steps - length + 1, (1,), generator=g))
        x = torch.nn.functional.interpolate(x[:, :, start:start + length], size=steps, mode="linear",
                                            align_corners=True)
    s = int(torch.randint(0, SHIFT + 1, (1,), generator=g))
    if s:
        x = torch.cat([x[:, :, :1].expand(n, c, s), x[:, :, :-s]], 2)
    return x + NOISE * torch.randn(x.shape, generator=g)


def fit(X, y, w, n_classes, arch="cnn"):
    """A trained network from windows X [n, channels, steps], class indices y and weights w."""
    torch.manual_seed(SEED)
    random.seed(SEED)
    g = torch.Generator().manual_seed(SEED)
    X, y, w = torch.tensor(X), torch.tensor(y), torch.tensor(w, dtype=torch.float32)
    net = ARCH[arch](X.shape[1], n_classes)
    per_epoch = -(-len(X) // BATCH)
    epochs = min(MAX_EPOCHS, max(EPOCHS, -(-MIN_UPDATES // per_epoch)))
    opt = torch.optim.Adam(net.parameters(), lr=LR, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    lossf = nn.CrossEntropyLoss(reduction="none")
    net.train()
    for _ in range(epochs):
        order = torch.randperm(len(X), generator=g)
        for k in range(per_epoch):
            idx = order[k * BATCH:(k + 1) * BATCH]
            loss = (lossf(net(augment(X[idx], g)), y[idx]) * w[idx]).sum() / w[idx].sum()
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()
    net.eval()
    return net


def proba(net, X):
    with torch.no_grad():
        return torch.softmax(net(torch.tensor(X)), 1).numpy()
