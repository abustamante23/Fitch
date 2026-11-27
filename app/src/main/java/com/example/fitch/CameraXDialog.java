package com.example.fitch;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.Button;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.camera.core.Camera;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageCapture;
import androidx.camera.core.ImageCaptureException;
import androidx.camera.core.Preview;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.core.content.ContextCompat;
import androidx.lifecycle.LifecycleOwner;

import com.google.common.util.concurrent.ListenableFuture;

import java.io.File;
import java.util.concurrent.ExecutionException;

public class CameraXDialog extends Dialog {

    public interface OnPhotoCapturedListener {
        void onPhotoCaptured(Bitmap bitmap, File photoFile);
    }

    private final LifecycleOwner lifecycleOwner;
    private final OnPhotoCapturedListener listener;

    private PreviewView cameraPreviewView;
    private ProcessCameraProvider cameraProvider;
    private ImageCapture imageCapture;

    private int lensFacing = CameraSelector.LENS_FACING_BACK;

    public CameraXDialog(@NonNull Context context, LifecycleOwner lifecycleOwner, OnPhotoCapturedListener listener) {
        super(context, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        this.lifecycleOwner = lifecycleOwner;
        this.listener = listener;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        setContentView(R.layout.dialog_camerax);

        if (getWindow() != null) {
            getWindow().setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        }

        cameraPreviewView = findViewById(R.id.cameraPreviewView);
        Button btnSwitchCamera = findViewById(R.id.btnSwitchCamera);
        Button btnCapturePhoto = findViewById(R.id.btnCapturePhoto);
        Button btnCloseCamera = findViewById(R.id.btnCloseCamera);

        startCamera();

        btnSwitchCamera.setOnClickListener(v -> switchLenses());

        btnCapturePhoto.setOnClickListener(v -> takePicture());

        btnCloseCamera.setOnClickListener(v -> dismiss());
    }

    private void startCamera() {
        ListenableFuture<ProcessCameraProvider> cameraProviderFuture = ProcessCameraProvider.getInstance(getContext());
        cameraProviderFuture.addListener(() -> {
            try {
                cameraProvider = cameraProviderFuture.get();
                bindPreview(cameraProvider);
            } catch (ExecutionException | InterruptedException e) {
                e.printStackTrace();
                Toast.makeText(getContext(), "Error starting CameraX: " + e.getMessage(), Toast.LENGTH_SHORT).show();
            }
        }, ContextCompat.getMainExecutor(getContext()));
    }

    private void bindPreview(@NonNull ProcessCameraProvider pcp) {
        pcp.unbindAll();

        Preview preview = new Preview.Builder().build();
        preview.setSurfaceProvider(cameraPreviewView.getSurfaceProvider());

        CameraSelector cameraSelector = new CameraSelector.Builder()
                .requireLensFacing(lensFacing)
                .build();

        imageCapture = new ImageCapture.Builder().build();

        try {
            pcp.bindToLifecycle(lifecycleOwner, cameraSelector, imageCapture, preview);
        } catch (Exception e) {
            e.printStackTrace();
            Toast.makeText(getContext(), "Failed to bind CameraX lifecycle", Toast.LENGTH_SHORT).show();
        }
    }

    private void switchLenses() {
        if (cameraProvider == null) return;
        if (lensFacing == CameraSelector.LENS_FACING_BACK) {
            lensFacing = CameraSelector.LENS_FACING_FRONT;
        } else {
            lensFacing = CameraSelector.LENS_FACING_BACK;
        }
        bindPreview(cameraProvider);
    }

    private void takePicture() {
        if (imageCapture == null) return;

        File photoFile = new File(getContext().getCacheDir(), "camerax_temp_" + System.currentTimeMillis() + ".jpg");
        ImageCapture.OutputFileOptions options = new ImageCapture.OutputFileOptions.Builder(photoFile).build();

        imageCapture.takePicture(options, ContextCompat.getMainExecutor(getContext()), new ImageCapture.OnImageSavedCallback() {
            @Override
            public void onImageSaved(@NonNull ImageCapture.OutputFileResults outputFileResults) {
                Bitmap bitmap = ImageUtils.loadOrientedBitmap(photoFile.getAbsolutePath());
                if (listener != null && bitmap != null) {
                    listener.onPhotoCaptured(bitmap, photoFile);
                }
                dismiss();
            }

            @Override
            public void onError(@NonNull ImageCaptureException exception) {
                exception.printStackTrace();
                Toast.makeText(getContext(), "CameraX capture error: " + exception.getMessage(), Toast.LENGTH_SHORT).show();
            }
        });
    }

    @Override
    public void onDetachedFromWindow() {
        super.onDetachedFromWindow();
        if (cameraProvider != null) {
            cameraProvider.unbindAll();
        }
    }
}
