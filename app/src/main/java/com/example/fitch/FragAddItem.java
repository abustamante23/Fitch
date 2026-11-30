package com.example.fitch;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;

import java.io.File;
import java.io.FileOutputStream;

import okhttp3.MediaType;
import okhttp3.MultipartBody;
import okhttp3.RequestBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragAddItem extends Fragment {

    private ImageView imgCapturedPreview;
    private TextView imageError;
    private TextView tvScreenTitle;
    private EditText userItemName;
    private EditText userColor;
    private ActivityResultLauncher<Intent> cameraLauncher;
    private ActivityResultLauncher<Intent> galleryLauncher;
    private ActivityResultLauncher<String> requestPermissionLauncher;
    private Bitmap capturedBitmap = null;
    private boolean hasSelectedNewImage = false;
    private boolean isSubmitting = false;

    private Spinner userCategory;
    private Spinner userPattern;
    private SeekBar seekBarFormality;
    private SeekBar seekBarWarmth;
    private TextView formalityLabel;
    private TextView warmthLabel;
    private CheckBox cbWaterproof;

    private int editingItemId = -1; // -1 means creating new, otherwise editing this ID
    private Uri photoUri = null;
    private String existingImagePath = null;
    private int saveSessionId = 0;
    private String rotationTempFilePath = null;
    private Button btnAddToWardrobe;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_add_item, container, false);

        imgCapturedPreview = view.findViewById(R.id.imgCapturedPreview);
        imageError = view.findViewById(R.id.imageError);
        tvScreenTitle = view.findViewById(R.id.tvScreenTitle);
        TextView btnBack = view.findViewById(R.id.btnBack);
        btnAddToWardrobe = view.findViewById(R.id.btnAddToWardrobe);
        userItemName = view.findViewById(R.id.userItemName);
        userColor = view.findViewById(R.id.userColor);

        userCategory = view.findViewById(R.id.userCategory);
        userPattern = view.findViewById(R.id.userPattern);
        seekBarFormality = view.findViewById(R.id.seekBarFormality);
        seekBarWarmth = view.findViewById(R.id.seekBarWarmth);
        formalityLabel = view.findViewById(R.id.formalityLabel);
        warmthLabel = view.findViewById(R.id.warmthLabel);
        cbWaterproof = view.findViewById(R.id.cbWaterproof);

        // Populate Category Spinner
        String[] categories = {"Top", "Bottom", "Shoes", "Outerwear"};
        ArrayAdapter<String> catAdapter = new ArrayAdapter<>(requireContext(), android.R.layout.simple_spinner_item, categories);
        catAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        userCategory.setAdapter(catAdapter);

        // Populate Pattern Spinner
        String[] patterns = {"SOLID", "STRIPES", "PLAID", "GEOMETRIC", "FLORAL", "GRAPHIC", "DOTTED", "SUBTLE"};
        ArrayAdapter<String> patternAdapter = new ArrayAdapter<>(requireContext(), android.R.layout.simple_spinner_item, patterns);
        patternAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        userPattern.setAdapter(patternAdapter);

        // Formality Seekbar Listener (1-10)
        seekBarFormality.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                int val = progress + 1;
                formalityLabel.setText("Formality (1-10): " + val);
            }

            @Override
            public void onStartTrackingTouch(SeekBar seekBar) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar seekBar) {
            }
        });

        // Warmth Seekbar Listener (1-10)
        seekBarWarmth.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                int val = progress + 1;
                warmthLabel.setText("Warmth (1-10): " + val);
            }

            @Override
            public void onStartTrackingTouch(SeekBar seekBar) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar seekBar) {
            }
        });

        // Check if we passed item data for EDIT mode
        if (getArguments() != null && getArguments().containsKey("item_id")) {
            editingItemId = getArguments().getInt("item_id");

            userItemName.setText(getArguments().getString("item_name"));
            userColor.setText(getArguments().getString("item_color"));

            // Set Spinners if values match
            String category = getArguments().getString("item_category");
            if (category != null) {
                for (int i = 0; i < categories.length; i++) {
                    if (categories[i].equalsIgnoreCase(category)) {
                        userCategory.setSelection(i);
                        break;
                    }
                }
            }

            String pattern = getArguments().getString("item_pattern");
            if (pattern != null) {
                for (int i = 0; i < patterns.length; i++) {
                    if (patterns[i].equalsIgnoreCase(pattern)) {
                        userPattern.setSelection(i);
                        break;
                    }
                }
            }

            int formality = getArguments().getInt("item_formality", 5);
            seekBarFormality.setProgress(formality - 1);
            formalityLabel.setText("Formality (1-10): " + formality);

            int warmth = getArguments().getInt("item_warmth", 5);
            seekBarWarmth.setProgress(warmth - 1);
            warmthLabel.setText("Warmth (1-10): " + warmth);

            cbWaterproof.setChecked(getArguments().getBoolean("item_waterproof", false));

            // Load existing image if available
            existingImagePath = getArguments().getString("item_image_uri");
            if (existingImagePath != null && !existingImagePath.isEmpty()) {
                ImageLoader.loadImage(getContext(), existingImagePath, imgCapturedPreview, R.mipmap.camera_icon);
                imageError.setVisibility(View.GONE);
            }

            if (tvScreenTitle != null) {
                tvScreenTitle.setText("Edit Item");
            }

            btnAddToWardrobe.setText("Save Changes");
        }

        // Camera Launcher
        cameraLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (result.getResultCode() == Activity.RESULT_OK) {
                        try {
                            if (photoUri != null) {
                                capturedBitmap = ImageUtils.loadOrientedBitmap(requireContext(), photoUri);
                                if (capturedBitmap != null) {
                                    hasSelectedNewImage = true;
                                    imgCapturedPreview.setImageBitmap(capturedBitmap);
                                    imageError.setVisibility(View.GONE);
                                }
                            }
                        } catch (Exception e) {
                            e.printStackTrace();
                            ApiErrorHelper.showToastSafe(FragAddItem.this, "Failed to load captured photo");
                        }
                    }
                }
        );

        // Gallery Launcher
        galleryLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (result.getResultCode() == Activity.RESULT_OK && result.getData() != null) {
                        Uri selectedImageUri = result.getData().getData();
                        try {
                            capturedBitmap = ImageUtils.loadOrientedBitmap(requireContext(), selectedImageUri);
                            if (capturedBitmap != null) {
                                hasSelectedNewImage = true;
                                imgCapturedPreview.setImageBitmap(capturedBitmap);
                                imageError.setVisibility(View.GONE);
                            }
                        } catch (Exception e) {
                            e.printStackTrace();
                            ApiErrorHelper.showToastSafe(FragAddItem.this, "Failed to load image from gallery");
                        }
                    }
                }
        );

        // Permission Launcher for Camera
        requestPermissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestPermission(),
                isGranted -> {
                    if (isGranted) {
                        openCameraX();
                    } else {
                        ApiErrorHelper.showToastSafe(FragAddItem.this, "Camera permission is required to take photos");
                    }
                }
        );

        // Click image preview to choose between Camera or Gallery
        imgCapturedPreview.setOnClickListener(v -> {
            CharSequence[] options = {"Take Photo", "Choose from Gallery", "Cancel"};
            new AlertDialog.Builder(requireContext())
                    .setTitle("Select Item Photo")
                    .setItems(options, (dialog, item) -> {
                        if (options[item].equals("Take Photo")) {
                            openCameraX();
                        } else if (options[item].equals("Choose from Gallery")) {
                            openGallery();
                        } else {
                            dialog.dismiss();
                        }
                    })
                    .show();
        });

        btnBack.setOnClickListener(v -> Navigation.findNavController(v).popBackStack());

        // Add or Update Wardrobe Click
        btnAddToWardrobe.setOnClickListener(v -> {
            if (isSubmitting) return;
            String name = userItemName.getText().toString().trim();
            String category = userCategory.getSelectedItem().toString().toUpperCase();
            String primary_color = userColor.getText().toString().trim();
            String pattern = userPattern.getSelectedItem().toString();
            int formality = seekBarFormality.getProgress() + 1;
            int warmth = seekBarWarmth.getProgress() + 1;
            boolean waterproof = cbWaterproof.isChecked();

            boolean isValid = true;

            // Image validation: either new captured/selected bitmap OR existing server image in edit mode
            boolean hasValidImage = (capturedBitmap != null) || (editingItemId != -1 && existingImagePath != null && !existingImagePath.isEmpty());
            if (!hasValidImage) {
                imageError.setVisibility(View.VISIBLE);
                isValid = false;
            } else {
                imageError.setVisibility(View.GONE);
            }

            if (name.isEmpty()) {
                userItemName.setError("Item name is required");
                isValid = false;
            }

            if (primary_color.isEmpty()) {
                userColor.setError("Primary color is required");
                isValid = false;
            }

            if (!isValid) return;
            isSubmitting = true;

            Button activeBtn = getActiveSubmitButton();
            if (activeBtn != null) {
                activeBtn.setEnabled(false);
                activeBtn.setText("Saving...");
            }

            final int activeSession = ++saveSessionId;

            ClothingItem item = new ClothingItem(name, category, primary_color, pattern, formality, warmth, waterproof);
            if (editingItemId != -1 && existingImagePath != null && !existingImagePath.isEmpty()) {
                item.setImageUri(existingImagePath);
            }
            ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

            if (editingItemId != -1) {
                // --- EDIT MODE (PUT) ---
                apiService.updateItem(editingItemId, item).enqueue(new Callback<ClothingItem>() {
                    @Override
                    public void onResponse(Call<ClothingItem> call, Response<ClothingItem> response) {
                        if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragAddItem.this, response)) {
                            Button activeBtn = getActiveSubmitButton();
                            if (activeBtn != null) {
                                activeBtn.setEnabled(true);
                                activeBtn.setText("Save Changes");
                            }
                            isSubmitting = false;
                            return;
                        }
                        if (response.isSuccessful()) {
                            if (hasSelectedNewImage && capturedBitmap != null) {
                                Button activeBtn = getActiveSubmitButton();
                                if (activeBtn != null) activeBtn.setText("Uploading Image...");
                                uploadImageToBackend(editingItemId, capturedBitmap, activeSession, () -> {
                                    getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                                    ApiErrorHelper.showToastSafe(FragAddItem.this, "Item updated successfully!");
                                    Navigation.findNavController(v).popBackStack();
                                }, () -> {
                                    Button aBtn = getActiveSubmitButton();
                                    if (aBtn != null) {
                                        aBtn.setEnabled(true);
                                        aBtn.setText("Save Changes");
                                    }
                                });
                            } else {
                                isSubmitting = false;
                                getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                                ApiErrorHelper.showToastSafe(FragAddItem.this, "Item updated successfully!");
                                Navigation.findNavController(v).popBackStack();
                            }
                        } else {
                            Button aBtn = getActiveSubmitButton();
                            if (aBtn != null) {
                                aBtn.setEnabled(true);
                                aBtn.setText("Save Changes");
                            }
                            isSubmitting = false;
                            String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Server error");
                            ApiErrorHelper.showToastSafe(FragAddItem.this, errorMsg);
                        }
                    }

                    @Override
                    public void onFailure(Call<ClothingItem> call, Throwable t) {
                        isSubmitting = false;
                        String resetLabel = (editingItemId != -1) ? "Save Changes" : "Add to Wardrobe";
                        ApiErrorHelper.runOnMainIfAlive(FragAddItem.this, () -> {
                            Button aBtn = getActiveSubmitButton();
                            if (aBtn != null) {
                                aBtn.setEnabled(true);
                                aBtn.setText(resetLabel);
                            }
                        });
                        ApiErrorHelper.showToastSafe(FragAddItem.this, ApiErrorHelper.getNetworkErrorMessage(t));
                    }
                });
            } else {
                // --- CREATE MODE (POST) ---
                apiService.addItem(item).enqueue(new Callback<ClothingItem>() {
                    @Override
                    public void onResponse(Call<ClothingItem> call, Response<ClothingItem> response) {
                        if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragAddItem.this, response)) {
                            Button activeBtn = getActiveSubmitButton();
                            if (activeBtn != null) {
                                activeBtn.setEnabled(true);
                                activeBtn.setText("Add to Wardrobe");
                            }
                            isSubmitting = false;
                            return;
                        }
                        if (response.isSuccessful() && response.body() != null) {
                            ClothingItem createdItem = response.body();
                            if (capturedBitmap != null) {
                                Button activeBtn = getActiveSubmitButton();
                                if (activeBtn != null) activeBtn.setText("Uploading Image...");
                                uploadImageToBackend(createdItem.getId(), capturedBitmap, activeSession, () -> {
                                    getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                                    ApiErrorHelper.showToastSafe(FragAddItem.this, "Item added to wardrobe!");
                                    Navigation.findNavController(v).popBackStack();
                                }, () -> {
                                    Button aBtn = getActiveSubmitButton();
                                    if (aBtn != null) {
                                        aBtn.setEnabled(true);
                                        aBtn.setText("Add to Wardrobe");
                                    }
                                });
                            } else {
                                isSubmitting = false;
                                getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                                ApiErrorHelper.showToastSafe(FragAddItem.this, "Item added to wardrobe!");
                                Navigation.findNavController(v).popBackStack();
                            }
                        } else {
                            Button aBtn = getActiveSubmitButton();
                            if (aBtn != null) {
                                aBtn.setEnabled(true);
                                aBtn.setText("Add to Wardrobe");
                            }
                            isSubmitting = false;
                            String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Server error");
                            ApiErrorHelper.showToastSafe(FragAddItem.this, errorMsg);
                        }
                    }

                    @Override
                    public void onFailure(Call<ClothingItem> call, Throwable t) {
                        isSubmitting = false;
                        String resetLabel = (editingItemId != -1) ? "Save Changes" : "Add to Wardrobe";
                        ApiErrorHelper.runOnMainIfAlive(FragAddItem.this, () -> {
                            Button aBtn = getActiveSubmitButton();
                            if (aBtn != null) {
                                aBtn.setEnabled(true);
                                aBtn.setText(resetLabel);
                            }
                        });
                        ApiErrorHelper.showToastSafe(FragAddItem.this, ApiErrorHelper.getNetworkErrorMessage(t));
                    }
                });
            }
        });

        return view;
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        super.onViewCreated(view, savedInstanceState);
        if (savedInstanceState != null) {
            editingItemId = savedInstanceState.getInt("editing_item_id", editingItemId);
            hasSelectedNewImage = savedInstanceState.getBoolean("has_selected_new_image", hasSelectedNewImage);
            existingImagePath = savedInstanceState.getString("existing_image_path", existingImagePath);
            String savedPhotoUri = savedInstanceState.getString("photo_uri");
            if (savedPhotoUri != null) {
                photoUri = Uri.parse(savedPhotoUri);
            }
            String capturedPath = savedInstanceState.getString("captured_bitmap_path");
            if (capturedPath != null && new File(capturedPath).exists()) {
                capturedBitmap = ImageUtils.loadOrientedBitmap(capturedPath);
                if (capturedBitmap != null) {
                    imgCapturedPreview.setImageBitmap(capturedBitmap);
                    imageError.setVisibility(View.GONE);
                }
            }

            // Restore form input state
            String savedName = savedInstanceState.getString("form_item_name");
            if (savedName != null && userItemName != null) {
                userItemName.setText(savedName);
            }
            String savedColor = savedInstanceState.getString("form_item_color");
            if (savedColor != null && userColor != null) {
                userColor.setText(savedColor);
            }
            String savedCategory = savedInstanceState.getString("form_category");
            if (savedCategory != null && userCategory != null && userCategory.getAdapter() != null) {
                for (int i = 0; i < userCategory.getAdapter().getCount(); i++) {
                    if (savedCategory.equals(String.valueOf(userCategory.getAdapter().getItem(i)))) {
                        userCategory.setSelection(i);
                        break;
                    }
                }
            }
            String savedPattern = savedInstanceState.getString("form_pattern");
            if (savedPattern != null && userPattern != null && userPattern.getAdapter() != null) {
                for (int i = 0; i < userPattern.getAdapter().getCount(); i++) {
                    if (savedPattern.equals(String.valueOf(userPattern.getAdapter().getItem(i)))) {
                        userPattern.setSelection(i);
                        break;
                    }
                }
            }
            int savedFormality = savedInstanceState.getInt("form_formality", -1);
            if (savedFormality >= 0 && seekBarFormality != null && formalityLabel != null) {
                seekBarFormality.setProgress(savedFormality);
                formalityLabel.setText("Formality (1-10): " + (savedFormality + 1));
            }
            int savedWarmth = savedInstanceState.getInt("form_warmth", -1);
            if (savedWarmth >= 0 && seekBarWarmth != null && warmthLabel != null) {
                seekBarWarmth.setProgress(savedWarmth);
                warmthLabel.setText("Warmth (1-10): " + (savedWarmth + 1));
            }
            if (cbWaterproof != null) {
                cbWaterproof.setChecked(savedInstanceState.getBoolean("form_waterproof", cbWaterproof.isChecked()));
            }
        }
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putInt("editing_item_id", editingItemId);
        outState.putBoolean("has_selected_new_image", hasSelectedNewImage);
        if (existingImagePath != null) {
            outState.putString("existing_image_path", existingImagePath);
        }
        if (photoUri != null) {
            outState.putString("photo_uri", photoUri.toString());
        }
        if (capturedBitmap != null && isAdded()) {
            try {
                File tempFile = new File(requireContext().getCacheDir(), "rotation_temp_" + System.currentTimeMillis() + ".jpg");
                FileOutputStream fos = new FileOutputStream(tempFile);
                capturedBitmap.compress(Bitmap.CompressFormat.JPEG, 90, fos);
                fos.flush();
                fos.close();
                rotationTempFilePath = tempFile.getAbsolutePath();
                outState.putString("captured_bitmap_path", rotationTempFilePath);
            } catch (Exception e) {
                e.printStackTrace();
            }
        }

        // Form input state
        if (userItemName != null) {
            outState.putString("form_item_name", userItemName.getText().toString());
        }
        if (userColor != null) {
            outState.putString("form_item_color", userColor.getText().toString());
        }
        if (userCategory != null) {
            outState.putString("form_category", userCategory.getSelectedItem().toString());
        }
        if (userPattern != null) {
            outState.putString("form_pattern", userPattern.getSelectedItem().toString());
        }
        if (seekBarFormality != null) {
            outState.putInt("form_formality", seekBarFormality.getProgress());
        }
        if (seekBarWarmth != null) {
            outState.putInt("form_warmth", seekBarWarmth.getProgress());
        }
        if (cbWaterproof != null) {
            outState.putBoolean("form_waterproof", cbWaterproof.isChecked());
        }
    }

    @Override
    public void onDestroyView() {
        super.onDestroyView();
        isSubmitting = false;
        if (rotationTempFilePath != null) {
            File f = new File(rotationTempFilePath);
            if (f.exists()) {
                //noinspection ResultOfMethodCallIgnored
                f.delete();
            }
            rotationTempFilePath = null;
        }
    }

    private Button getActiveSubmitButton() {
        View root = getView();
        if (root != null) {
            Button b = root.findViewById(R.id.btnAddToWardrobe);
            if (b != null) return b;
        }
        return btnAddToWardrobe;
    }

    private void uploadImageToBackend(int itemId, Bitmap bitmap, int sessionId, Runnable onSuccess, Runnable onFailure) {
        if (bitmap == null) {
            isSubmitting = false;
            onSuccess.run();
            return;
        }

        String resetLabel = (editingItemId != -1) ? "Save Changes" : "Add to Wardrobe";

        try {
            File cacheFile = new File(requireContext().getCacheDir(), "upload_temp_" + System.currentTimeMillis() + ".jpg");
            FileOutputStream fos = new FileOutputStream(cacheFile);
            bitmap.compress(Bitmap.CompressFormat.JPEG, 90, fos);
            fos.flush();
            fos.close();

            RequestBody requestFile = RequestBody.create(cacheFile, MediaType.parse("image/jpeg"));
            MultipartBody.Part body = MultipartBody.Part.createFormData("file", cacheFile.getName(), requestFile);

            ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
            apiService.uploadItemImage(itemId, body).enqueue(new Callback<ImageUploadResponse>() {
                @Override
                public void onResponse(Call<ImageUploadResponse> call, Response<ImageUploadResponse> response) {
                    if (cacheFile.exists()) {
                        cacheFile.delete();
                    }
                    if (!isAdded() || sessionId != saveSessionId) {
                        isSubmitting = false;
                        return;
                    }
                    if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragAddItem.this, response)) {
                        Button activeBtn = getActiveSubmitButton();
                        if (activeBtn != null) {
                            activeBtn.setEnabled(true);
                            activeBtn.setText(resetLabel);
                        }
                        isSubmitting = false;
                        return;
                    }
                    isSubmitting = false;
                    if (response.isSuccessful()) {
                        Button activeBtn = getActiveSubmitButton();
                        if (activeBtn != null) {
                            activeBtn.setEnabled(true);
                            activeBtn.setText(resetLabel);
                        }
                        if (getActivity() != null) {
                            requireActivity().runOnUiThread(onSuccess);
                        }
                    } else {
                        if (getActivity() != null) {
                            requireActivity().runOnUiThread(() -> {
                                String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Image upload failed");
                                ApiErrorHelper.showToastSafe(FragAddItem.this, errorMsg);
                                Button activeBtn = getActiveSubmitButton();
                                if (activeBtn != null) {
                                    activeBtn.setEnabled(true);
                                    activeBtn.setText(resetLabel);
                                }
                                if (onFailure != null) onFailure.run();
                            });
                        }
                    }
                }

                @Override
                public void onFailure(Call<ImageUploadResponse> call, Throwable t) {
                    if (cacheFile.exists()) {
                        cacheFile.delete();
                    }
                    isSubmitting = false;
                    if (!isAdded() || sessionId != saveSessionId) return;
                    if (getActivity() != null) {
                        requireActivity().runOnUiThread(() -> {
                            ApiErrorHelper.showToastSafe(FragAddItem.this, ApiErrorHelper.getNetworkErrorMessage(t));
                            Button activeBtn = getActiveSubmitButton();
                            if (activeBtn != null) {
                                activeBtn.setEnabled(true);
                                activeBtn.setText(resetLabel);
                            }
                            if (onFailure != null) onFailure.run();
                        });
                    }
                }
            });
        } catch (Exception e) {
            e.printStackTrace();
            isSubmitting = false;
            ApiErrorHelper.showToastSafe(FragAddItem.this, "Failed to prepare image for upload");
            Button activeBtn = getActiveSubmitButton();
            if (activeBtn != null) {
                activeBtn.setEnabled(true);
                activeBtn.setText(resetLabel);
            }
            if (onFailure != null) onFailure.run();
        }
    }

    private void openCameraX() {
        if (ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            CameraXDialog cameraDialog = new CameraXDialog(requireContext(), getViewLifecycleOwner(), (bitmap, photoFile) -> {
                capturedBitmap = bitmap;
                hasSelectedNewImage = true;
                imgCapturedPreview.setImageBitmap(capturedBitmap);
                imageError.setVisibility(View.GONE);
            });
            cameraDialog.show();
        } else {
            requestPermissionLauncher.launch(Manifest.permission.CAMERA);
        }
    }

    private void openCamera() {
        if (ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            Intent takePictureIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            try {
                File photoFile = new File(requireContext().getCacheDir(), "camera_temp_" + System.currentTimeMillis() + ".jpg");
                photoUri = FileProvider.getUriForFile(
                        requireContext(),
                        requireContext().getPackageName() + ".fileprovider",
                        photoFile
                );

                takePictureIntent.putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
                takePictureIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                cameraLauncher.launch(takePictureIntent);
            } catch (Exception e) {
                e.printStackTrace();
                ApiErrorHelper.showToastSafe(FragAddItem.this, "Unable to open camera");
            }
        } else {
            requestPermissionLauncher.launch(Manifest.permission.CAMERA);
        }
    }

    private void openGallery() {
        Intent pickPhotoIntent = new Intent(Intent.ACTION_PICK, MediaStore.Images.Media.EXTERNAL_CONTENT_URI);
        try {
            galleryLauncher.launch(pickPhotoIntent);
        } catch (Exception e) {
            e.printStackTrace();
            ApiErrorHelper.showToastSafe(FragAddItem.this, "Unable to open gallery");
        }
    }
}