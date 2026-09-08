// Copyright Epic Games, Inc. All Rights Reserved.

#include "EditorModule.h"

#define LOCTEXT_NAMESPACE "FMyGameEditorModule"

void FMyGameEditorModule::StartupModule()
{
	// Editor module startup
}

void FMyGameEditorModule::ShutdownModule()
{
	// Editor module shutdown
}

#undef LOCTEXT_NAMESPACE

IMPLEMENT_MODULE(FMyGameEditorModule, MyGameEditor);
