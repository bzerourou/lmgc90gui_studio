# -*- coding: utf-8 -*-
# Script de calcul genere automatiquement par LMGC90_GUI
# Projet    : 'engine_demo'
# Dimension : 2D

from pylmgc90 import chipy

chipy.Initialize()
chipy.checkDirectories()

# ── Parametres generaux ──────────────────────────────────────
dim    = 2
mhyp   = 1

dt          = 0.001
nb_steps    = 2000
theta       = 0.5

Rloc_tol    = 0.05

tol         = 0.0001666
relax       = 1.0
norm        = 'Quad '
gs_it1      = 50
gs_it2      = 1000
solver_type = 'Stored_Delassus_Loops         '

freq_write   = 50
freq_display = 50

# ── Configuration ───────────────────────────────────────────
chipy.SetDimension(dim, mhyp)
chipy.utilities_logMes('INIT TIME STEPPING')
chipy.TimeEvolution_SetTimeStep(dt)
chipy.Integrator_InitTheta(theta)

chipy.ReadDatbox(deformable=False)

chipy.utilities_DisableLogMes()

chipy.utilities_logMes('DISPLAY & WRITE')
chipy.OpenDisplayFiles()
chipy.OpenPostproFiles()

chipy.utilities_logMes('COMPUTE MASS')
chipy.ComputeMass()

# ── Boucle de calcul ─────────────────────────────────────
for k in range(nb_steps):
    chipy.utilities_logMes('INCREMENT STEP')
    chipy.IncrementStep()

    chipy.utilities_logMes('COMPUTE Fext/Fint - RBDY2')
    chipy.ComputeFext()
    chipy.ComputeBulk()
    chipy.utilities_logMes('COMPUTE Free Velocity - RBDY2')
    chipy.ComputeFreeVelocity()

    chipy.utilities_logMes('SELECT PROX TACTORS')
    chipy.SelectProxTactors()

    chipy.utilities_logMes('RESOLUTION')
    chipy.RecupRloc(Rloc_tol)
    chipy.ExSolver(solver_type, norm, tol, relax, gs_it1, gs_it2)
    chipy.UpdateTactBehav()
    chipy.StockRloc()

    chipy.utilities_logMes('COMPUTE DOF')
    chipy.ComputeDof()

    chipy.utilities_logMes('UPDATE DOF')
    chipy.UpdateStep()

    chipy.utilities_logMes('WRITE OUT')
    chipy.WriteOut(freq_write)

    chipy.utilities_logMes('VISU & POSTPRO')
    chipy.WriteDisplayFiles(freq_display)
    chipy.WritePostproFiles()

chipy.CloseDisplayFiles()
chipy.ClosePostproFiles()
chipy.Finalize()

print('CALCUL TERMINE')
